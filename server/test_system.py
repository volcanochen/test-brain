# -*- coding: utf-8 -*-
"""系统级全量测试：以真实 MCP 客户端（stdio）覆盖 kb_mcp 全部 15 工具、
G4/G5 门禁正反路径、审计留痕、自动分页、录入留痕 append-only 与回归项。

运行：python server/test_system.py
验收：退出码 0 = 全部场景通过；任何 FAIL 输出明细并退出码 1。

设计原则：
  - 只读场景直接打真实 KB；写场景只验证门禁与留痕，不向 KB 实体落盘
    （kb_commit 仅用非法提案/空确认名单，kb_ingest 只写 intake/ 留档区）。
  - task_run 允许真实执行（产物落 kb/runs/，append-only，属系统设计内行为）。
"""
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent

# 凭据走用户级环境变量（auth_ref: env://）；老终端未继承时从注册表补齐
if sys.platform == "win32":
    import winreg
    for _name in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
        if not os.environ.get(_name):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                    os.environ[_name] = winreg.QueryValueEx(k, _name)[0]
            except FileNotFoundError:
                pass

RESULTS = []


def check(name: str, cond: bool, detail: str = ""):
    RESULTS.append((name, bool(cond), detail))
    tag = "PASS" if cond else "FAIL"
    print(f"  [{tag}] {name}" + (f" —— {detail}" if detail and not cond else ""))


def jtext(resp) -> dict:
    return json.loads(resp.content[0].text)


async def run_all(session: ClientSession):
    tools = {t.name for t in (await session.list_tools()).tools}

    # ── S1 工具注册完备性 ─────────────────────────────
    print("\n== S1 工具注册 ==")
    expected = {"kb_search", "kb_get", "kb_trace", "kb_summary", "kb_howto",
                "kb_lint", "kb_propose", "kb_ingest", "kb_commit", "kb_gaps",
                "adapter_list", "data_fetch", "task_list", "task_preview", "task_run"}
    check("15 工具全部注册", tools == expected, f"缺失={expected - tools} 多余={tools - expected}")

    # ── S2 查询类正反路径 ─────────────────────────────
    print("\n== S2 查询类 ==")
    sm = jtext(await session.call_tool("kb_summary", {}))
    check("kb_summary 返回全貌", sm.get("total_entries", 0) >= 10,
          f"total_entries={sm.get('total_entries')}")

    hits = jtext(await session.call_tool("kb_search", {"query": "测试用例"}))["hits"]
    check("kb_search 全文命中", len(hits) > 0)

    hits_t = jtext(await session.call_tool("kb_search", {"query": "DMS", "type": "dataset"}))["hits"]
    check("kb_search type 过滤生效", hits_t and all(
        h["id"].startswith("ds.") for h in hits_t))

    hits_0 = jtext(await session.call_tool("kb_search", {"query": "zzz不存在的词xyzzy"}))["hits"]
    check("kb_search 无命中返回空列表", hits_0 == [])

    # 回归：曾因 date 字段 JSON 序列化崩溃的条目
    g = jtext(await session.call_tool("kb_get", {"id": "ds.dms.test-activities"}))
    check("kb_get 含 date 字段条目可序列化（回归）", "error" not in g and g.get("id"))

    g_err = jtext(await session.call_tool("kb_get", {"id": "no.such.entry"}))
    check("kb_get 不存在 id 返回 error", "error" in g_err)

    tr = jtext(await session.call_tool("kb_trace", {"id": "ds.dms.testcases", "direction": "both"}))
    check("kb_trace 返回路径", isinstance(tr.get("paths"), list))

    tr_err = jtext(await session.call_tool("kb_trace", {"id": "no.such.entry"}))
    check("kb_trace 不存在 id 返回 error", "error" in tr_err)

    # 回归（2026-12-09 KB 扩容口述录入）：① 检索命中活动记录表；② references 边可追且不重复；③ 更名条目可取
    hits_r = jtext(await session.call_tool("kb_search", {"query": "references"}))["hits"]
    hits_a = jtext(await session.call_tool("kb_search", {"query": "测试活动记录表"}))["hits"]
    ar_ids = {h["id"] for h in hits_r} | {h["id"] for h in hits_a}
    check("kb_search 命中 ds.dms.activity-records（references/测试活动记录表）",
          "ds.dms.activity-records" in ar_ids, str(sorted(ar_ids)))

    tr_p = jtext(await session.call_tool("kb_trace", {"id": "ds.dms.progress"}))
    ekeys = [(p["from"], p["rel"], p["to"]) for p in tr_p.get("paths", [])]
    check("kb_trace progress 正式路径含 tasks→references→progress 边且 (from,rel,to) 不重复",
          ("ds.dms.tasks", "references", "ds.dms.progress") in ekeys
          and len(ekeys) == len(set(ekeys)), str(ekeys))

    g_tp = jtext(await session.call_tool("kb_get", {"id": "art.dms.test-plan"}))
    check("kb_get art.dms.test-plan 返回测试计划书", g_tp.get("name") == "测试计划书",
          str(g_tp)[:120])

    ht = jtext(await session.call_tool("kb_howto", {"topic": "快照"}))
    # KB 尚未登记 flow/activity 条目 → 应返回明确的 error 而非异常崩溃；
    # 登记 flow 后此处应返回引用链（正向路径由 kb_lint 覆盖引用可解析性）
    check("kb_howto 未登记主题返回明确 error（不崩溃）",
          ("error" in ht and "未找到" in ht["error"]) or isinstance(ht.get("topics"), list),
          str(ht)[:120])

    gaps = jtext(await session.call_tool("kb_gaps", {}))
    check("kb_gaps 返回结构与键", "unknown_fields" in gaps and "pending_inferred_edges" in gaps)

    # ── S3 维护类：lint / ingest append-only / propose 校验 ──
    print("\n== S3 维护类 ==")
    lint = jtext(await session.call_tool("kb_lint", {}))
    check("kb_lint 退出码 0", lint.get("exit_code") == 0, str(lint.get("report"))[:200])

    intake_before = set((ROOT / "kb" / "intake").glob("*")) if (ROOT / "kb" / "intake").exists() else set()
    q1 = "系统测试口述留档A：冒烟用例每日执行，结果记录在 TMS 看板。"
    ing1 = jtext(await session.call_tool("kb_ingest", {"text": q1, "agent": "sys-test"}))
    p1 = ing1.get("intake_path")
    check("kb_ingest 原文留档落盘", p1 and Path(p1).exists())
    check("kb_ingest 原文逐字一致", p1 and q1 in Path(p1).read_text(encoding="utf-8"))

    q2 = "系统测试口述留档B：缺陷在修复合入后转入回归验证。"
    ing2 = jtext(await session.call_tool("kb_ingest", {"text": q2, "agent": "sys-test"}))
    p2 = ing2.get("intake_path")
    check("kb_ingest 两次留档互不覆盖（append-only）",
          p2 and Path(p2).exists() and Path(p2).read_text(encoding="utf-8").find("留档B") >= 0
          and Path(p1).read_text(encoding="utf-8").find("留档A") >= 0,
          f"p1={p1} p2={p2}")

    # 非法提案：缺必备字段 + 引用不存在的条目
    bad = jtext(await session.call_tool("kb_propose", {"diff": {
        "add": [{"id": "ds.sys-test-bad", "type": "dataset", "name": "bad"}],
        "edges": [{"from": "ds.sys-test-bad", "rel": "depends_on", "to": "no.such.entry"}]}}))
    check("kb_propose 非法提案返回 errors 非空",
          bad.get("valid") is False and len(bad.get("errors", [])) >= 2,
          str(bad)[:200])

    # 不可变字段触碰（source_quote 在 rules.yaml immutable_fields 中）
    imp = jtext(await session.call_tool("kb_propose", {"diff": {
        "update": [{"id": "ds.dms.testcases", "source_quote": "被篡改的原文"}]}}))
    check("kb_propose 触碰不可变字段被拒", imp.get("valid") is False, str(imp)[:150])

    # 合法提案结构（不 commit，不落盘）
    ok_prop = jtext(await session.call_tool("kb_propose", {"diff": {"add": [], "update": [], "edges": []}}))
    check("kb_propose 空提案 valid=True", ok_prop.get("valid") is True, str(ok_prop)[:150])

    # commit 门禁：confirm_ids 为空 → 不写入任何文件/边
    cm = jtext(await session.call_tool("kb_commit", {"candidates": {"add": []}, "confirm_ids": []}))
    check("kb_commit 空确认名单不落盘",
          cm.get("files") == [] and cm.get("edges") == 0 and cm.get("committed") is True,
          str(cm)[:150])

    # commit 门禁：非法候选被 gate 拒绝
    cm_bad = jtext(await session.call_tool("kb_commit", {"candidates": {
        "add": [{"id": "ds.sys-test-bad2", "type": "dataset", "name": "x"}]}, "confirm_ids": ["ds.sys-test-bad2"]}))
    check("kb_commit 非法候选被拒绝", not cm_bad.get("committed", True), str(cm_bad)[:150])

    # ── S4 data.fetch：门禁 + 自动分页 + 审计 ─────────
    print("\n== S4 data.fetch ==")
    adps = jtext(await session.call_tool("adapter_list", {}))["adapters"]
    check("adapter_list 返回注册表", len(adps) >= 1)

    df_err = jtext(await session.call_tool("data_fetch", {"dataset_id": "no.such.dataset"}))
    check("data_fetch 未知 dataset 返回 error", "error" in df_err)

    df_g5 = jtext(await session.call_tool("data_fetch", {
        "dataset_id": "ds.dms.testcases", "params": {"fetch_action": "no.such.action"}}))
    check("data_fetch fetch_action 未声明被 G5 拒绝",
          df_g5.get("denied") or not df_g5.get("ok"), str(df_g5)[:150])

    audit_log = ROOT / "kb" / "runs" / "tool-calls.jsonl"
    n_before = len(audit_log.read_text(encoding="utf-8").strip().splitlines()) if audit_log.exists() else 0
    df = jtext(await session.call_tool("data_fetch", {"dataset_id": "ds.dms.test-activities",
                                                      "params": {"page_size": 500}}))
    res = df.get("result", {})
    check("data_fetch 真实取数成功", df.get("ok") is True, json.dumps(df, ensure_ascii=False)[:200])
    check("自动分页聚合生效（auto_paginated=True）", res.get("auto_paginated") is True)
    check("聚合后 has_more=False", res.get("has_more") is False)
    check("聚合记录数一致（total_records == len(records)）",
          res.get("total_records") == len(res.get("records", [])) and len(res.get("records", [])) > 0)

    n_after = len(audit_log.read_text(encoding="utf-8").strip().splitlines())
    check("P6 审计留痕增长（append-only）", n_after > n_before, f"{n_before} -> {n_after}")

    # ── S5 task 引擎：G4/G5 门禁正反路径 ─────────────
    print("\n== S5 task 引擎 ==")
    tl = jtext(await session.call_tool("task_list", {}))
    check("task_list 返回任务模板", any(t["id"] == "task.dms-dataset-snapshot" for t in tl.get("tasks", [])))

    tid = "task.dms-dataset-snapshot"
    r0 = jtext(await session.call_tool("task_run", {"id": tid}))
    check("G4：无 token 的 run 被拒", r0.get("denied") and "G4" in str(r0.get("reason")))

    r1 = jtext(await session.call_tool("task_run", {"id": tid, "preview_token": "bogus-token"}))
    check("G4：伪造 token 的 run 被拒", r1.get("denied") and "G4" in str(r1.get("reason")))

    pv = jtext(await session.call_tool("task_preview", {"id": tid}))
    check("task_preview 返回 plan/risks/token",
          len(pv.get("plan", [])) > 0 and len(pv.get("preview_token", "")) == 64)

    tasks_dir = ROOT / "kb" / "runs" / "tasks"
    logs_before = len(list(tasks_dir.glob(f"{tid}-*.jsonl"))) if tasks_dir.exists() else 0
    rr = jtext(await session.call_tool("task_run", {"id": tid, "params": {},
                                                    "preview_token": pv["preview_token"]}))
    steps_ok = [s for s in rr.get("steps", []) if s.get("ok")]
    check("task_run 全步骤成功（十表快照）", rr.get("ok") and len(steps_ok) == len(rr.get("steps", [])),
          json.dumps(rr, ensure_ascii=False)[:300])
    logs_after = len(list(tasks_dir.glob(f"{tid}-*.jsonl")))
    check("任务执行日志 append-only 落盘", logs_after == logs_before + 1,
          f"{logs_before} -> {logs_after}")

    # token 一次性：同 token 重放应被拒（G4）
    r2 = jtext(await session.call_tool("task_run", {"id": tid, "params": {},
                                                    "preview_token": pv["preview_token"]}))
    check("G4：preview_token 不可重放", not r2.get("ok"), str(r2)[:150])


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=[str(ROOT / "server" / "kb_mcp.py")],
        cwd=str(ROOT), env={**os.environ})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await run_all(session)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [n for n, ok, d in RESULTS if not ok]
    print(f"\n===== 系统测试结果：{passed}/{len(RESULTS)} 通过 =====")
    if failed:
        for n in failed:
            print(f"  FAIL: {n}")
        sys.exit(1)
    print("PASS：系统级全量测试通过（15 工具 + 门禁正反路径 + 审计 + 分页 + 回归）")


if __name__ == "__main__":
    asyncio.run(main())

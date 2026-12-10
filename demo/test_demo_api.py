# -*- coding: utf-8 -*-
"""test_demo_api —— demo_server HTTP 接口测试，逐条对应 demo_client 推荐问题组。

前置：已启动 python demo/demo_server.py（http://localhost:8765）。
用法：
  python demo/test_demo_api.py            # 快速组（只读接口 + ingest 留档）
  python demo/test_demo_api.py --full     # 追加 task_run（真实取 10 表）与 /api/chat（需本地 LM Studio）

覆盖的 demo 用例 → 接口映射：
  🧭 全貌与现状        → GET  /api/summary、/api/gaps、POST /api/search
  📊 真实数据查询      → POST /api/data_fetch（fetch_action=feishu_base_search_records 条件查询）
  🧭 流程规范          → POST /api/howto（提测 / 周报）
  🧬 血缘与影响面      → POST /api/trace（上游 / 下游 / 双向）
  ⚙️ 任务执行 G4       → POST /api/task_list、/api/task_preview（干跑）；--full 才跑 /api/task_run
  🛡️ 门禁演示          → POST /api/data_fetch 未登记 id（拒绝）；realtime 超龄（denied 时 reason 必含 stale）
  📝 口述录入          → POST /api/ingest（写 kb/intake/，append-only 允许区）
回归：2026-12-10 两个修复——/v1 根地址兼容（chat）与 date 序列化（howto）；
2026-12-11 修复——模型手算毫秒时间戳算错年份导致"本月查询命中 0"（t_query_type_month
硬断言命中≥1；--full 的 t_chat 校验 Agent 生成的日期条件年份正确）。
"""
import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

BASE = "http://localhost:8765"
ACT = "ds.dms.test-activities"


def req(method, path, body=None, timeout=120):
    r = urllib.request.Request(BASE + path, data=json.dumps(body or {}).encode("utf-8"),
                               method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append((name, True, ""))
        print(f"[PASS] {name}" + (f" —— {detail}" if detail else ""))
    except Exception as e:
        RESULTS.append((name, False, str(e)))
        print(f"[FAIL] {name}: {e}")


def assert_ok(r):
    if not r.get("ok"):
        raise AssertionError(f"ok=False: {json.dumps(r, ensure_ascii=False)[:200]}")
    return r["data"]


def assert_fetch_ok(r):
    """data_fetch：外层 ok、内层 result.ok 都必须为真（防 no_credentials 类内层失败被放过）。"""
    d = assert_ok(r)
    if not d.get("result", {}).get("ok"):
        raise AssertionError(f"result.ok=False: {json.dumps(d.get('result'), ensure_ascii=False)[:200]}")
    return d


def month_range_ms():
    now = datetime.now()
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return int(first.timestamp() * 1000), int(nxt.timestamp() * 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="追加 task_run 与 /api/chat（慢，需 LM Studio）")
    args = ap.parse_args()

    # 就绪探测：服务未起则提示后退出
    try:
        req("GET", "/api/summary", timeout=10)
    except Exception:
        print("demo_server 未运行：请先执行 python server/demo_server.py，再跑本测试。")
        sys.exit(2)

    # ---------- 🧭 全貌与现状 ----------
    def t_summary():
        d = assert_ok(req("GET", "/api/summary"))
        assert d["total_entries"] > 0 and d["total_edges"] > 0, "条目/边为空"
        assert d["by_type"].get("dataset", 0) >= 10, "dataset 应不少于 10"
        return f"条目 {d['total_entries']} / 边 {d['total_edges']}"

    def t_gaps():
        d = assert_ok(req("GET", "/api/gaps"))
        assert "unknown_fields" in d and "pending_inferred_edges" in d
        return f"unknown {len(d['unknown_fields'])} / 待确认边 {len(d['pending_inferred_edges'])}"

    def t_search():
        d = assert_ok(req("POST", "/api/search", {"query": "测试活动跟踪"}))
        ids = [h["id"] for h in d]
        assert ACT in ids, f"未命中 {ACT}：{ids[:5]}"
        return f"命中 {len(d)} 条"

    # ---------- 📊 自然语言查真实数据的后端（条件查询接口） ----------
    def t_query_type_month():
        lo, hi = month_range_ms()
        d = assert_fetch_ok(req("POST", "/api/data_fetch", {
            "dataset_id": ACT,
            "params": {"fetch_action": "feishu_base_search_records",
                       "conditions": [
                           {"field_name": "提测类型", "operator": "is", "value": ["集成测试"]},
                           {"field_name": "提测日期", "operator": "isGreater", "value": [lo]},
                           {"field_name": "提测日期", "operator": "isLess", "value": [hi]}],
                       "conjunction": "and", "page_size": 20}}))
        recs = d["result"].get("records") or []
        # 硬断言：本月已知有集成测试数据（2026-12 有 53 条），0 条说明条件构造有问题
        assert len(recs) >= 1, ("本月集成测试命中 0 条——业务上本月必有数据，"
                                "疑似日期条件构造错误（回归点：模型手算时间戳算错年份）")
        for rec in recs:
            f = rec.get("fields") or {}
            assert "测试UID" in f or "提单号" in str(f)[:200], "返回记录缺关键列"
        return f"本月集成测试命中 {d['result'].get('matched_total', len(recs))} 条"

    def t_query_today():
        lo = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        d = assert_fetch_ok(req("POST", "/api/data_fetch", {
            "dataset_id": ACT,
            "params": {"fetch_action": "feishu_base_search_records",
                       "conditions": [{"field_name": "提测日期", "operator": "isGreater", "value": [lo]}],
                       "conjunction": "and", "page_size": 20}}))
        recs = d["result"].get("records") or []
        assert isinstance(recs, list), "返回记录应为列表"
        return f"今日新提测 {d['result'].get('matched_total', len(recs))} 条（0 条也是合法答案）"

    def t_query_doing():
        d = assert_fetch_ok(req("POST", "/api/data_fetch", {
            "dataset_id": ACT,
            "params": {"fetch_action": "feishu_base_search_records",
                       "conditions": [{"field_name": "状态", "operator": "is", "value": ["进行中"]}],
                       "conjunction": "and", "page_size": 20}}))
        recs = d["result"].get("records") or []
        assert len(recs) > 0, "进行中测试不应为空"
        return f"进行中 {d['result'].get('matched_total', len(recs))} 条"

    def t_fetch_plain():
        # data_fetch 会自动分页聚合（MAX_PAGES=20），page_size 只是每页大小，
        # 返回记录数可超过 page_size（demo 前端展示时才截断）
        d = assert_fetch_ok(req("POST", "/api/data_fetch", {"dataset_id": "ds.dms.releases",
                                                            "params": {"page_size": 3}}))
        recs = d["result"].get("records") or []
        assert len(recs) >= 1, "版本表现取 0 条"
        return f"版本表现取 {len(recs)} 条（auto_paginated={d['result'].get('auto_paginated', False)}，P1 本体不落盘）"

    # ---------- 🧭 流程规范 ----------
    def t_howto_submission():
        d = assert_ok(req("POST", "/api/howto", {"topic": "提测"}))
        chain_ids = [c.get("flow") for c in d.get("chain", [])]
        assert "flow.dms.test-submission" in chain_ids, f"链路缺提测流程：{chain_ids}"
        return "返回提测流程链（含 date 字段仍可 JSON 序列化——2026-12-10 回归点）"

    def t_howto_weekly():
        d = assert_ok(req("POST", "/api/howto", {"topic": "周报"}))
        chain_ids = [c.get("flow") for c in d.get("chain", [])]
        assert "flow.dms.weekly-report" in chain_ids, f"链路缺周报流程：{chain_ids}"
        return "返回周报流程链"

    # ---------- 🧬 血缘与影响面 ----------
    def t_trace_upstream():
        d = assert_ok(req("POST", "/api/trace", {"id": "ds.dms.testcases", "direction": "upstream"}))
        assert len(d.get("paths", [])) > 0, "用例表上游路径为空"
        return f"上游 {len(d['paths'])} 条路径"

    def t_trace_downstream():
        d = assert_ok(req("POST", "/api/trace", {"id": "ds.dms.features", "direction": "downstream"}))
        assert len(d.get("paths", [])) > 0, "功能表下游路径为空"
        return f"下游 {len(d['paths'])} 条路径"

    def t_trace_both():
        d = assert_ok(req("POST", "/api/trace", {"id": ACT, "direction": "both", "depth": 3}))
        assert len(d.get("paths", [])) > 0, "活动表双向路径为空"
        return f"双向 {len(d['paths'])} 条路径"

    # ---------- ⚙️ 任务执行（G4） ----------
    def t_task_list():
        d = assert_ok(req("GET", "/api/task_list"))
        ids = [t["id"] for t in d]
        assert "task.dms-dataset-snapshot" in ids, f"缺十表快照任务：{ids}"
        return f"共 {len(d)} 个任务模板"

    def t_task_preview():
        d = assert_ok(req("POST", "/api/task_preview", {"id": "task.dms-dataset-snapshot"}))
        assert len(d.get("plan", [])) == 10, f"干跑计划应为 10 步：{len(d.get('plan', []))}"
        assert any(k in d for k in ("preview_token", "token")), "干跑未签发 preview token（G4）"
        return "干跑 10 步 + token 已签发"

    def t_task_run():
        pv = assert_ok(req("POST", "/api/task_preview", {"id": "task.dms-dataset-snapshot"}))
        token = pv.get("preview_token") or pv.get("token")
        d = assert_ok(req("POST", "/api/task_run",
                          {"id": "task.dms-dataset-snapshot", "preview_token": token}, timeout=600))
        steps = d.get("steps", [])
        assert len(steps) == 10 and all(s.get("ok") for s in steps), "task_run 步骤未全过"
        return f"执行 {len(steps)}/10 步成功（审计落 kb/runs/）"

    # ---------- 🛡️ 门禁演示 ----------
    def t_gate_unknown_dataset():
        r = req("POST", "/api/data_fetch", {"dataset_id": "ds.not-exist", "params": {}})
        assert r.get("ok") is False or r.get("denied"), f"未登记表应被拒：{json.dumps(r, ensure_ascii=False)[:120]}"
        return "未登记 dataset 被服务层拒绝"

    def t_gate_freshness():
        r = req("POST", "/api/data_fetch", {"dataset_id": ACT, "params": {}})
        if r.get("ok"):
            return "freshness 通过（captured_at 未超龄）"
        assert r.get("denied") and "stale" in r.get("reason", ""), \
            f"denied 时 reason 应说明 stale：{r.get('reason')}"
        return "G6 拦截且 reason 说明 stale（可 confirm_stale 放行）"

    # ---------- 📝 口述录入 ----------
    def t_ingest():
        text = f"接口测试留档 {datetime.now().isoformat(timespec='seconds')}：演示用例自动验证条目"
        d = assert_ok(req("POST", "/api/ingest", {"text": text}))
        p = d.get("intake_path")
        assert p and Path(p).exists(), f"intake 未落盘：{d}"
        return f"原文留档 {Path(p).name}"

    # ---------- /api/chat（--full，需 LM Studio） ----------
    def t_chat():
        # 用含日期条件的真实问题（回归点：模型手算毫秒时间戳曾算错两年导致命中 0）
        r = assert_ok(req("POST", "/api/chat", {"question": "列出这个月提测的集成测试测试活动",
                                                "model": "", "base": "http://localhost:1234/v1"},
                        timeout=600))
        assert len(r.get("answer", "")) > 20, "回答过短"
        dq = [s for s in r.get("steps", []) if s["tool"] == "data_query"]
        assert dq, f"Agent 未调用 data_query：{' → '.join(s['tool'] for s in r.get('steps', []))}"

        def _year(v):
            """条件值年份：毫秒数字或 YYYY-MM-DD 字符串都解析，解析失败返回 None。"""
            try:
                n = float(v)
                if n > 1e11:
                    return datetime.fromtimestamp(n / 1000).year
            except (ValueError, TypeError, OSError, OverflowError):
                pass
            m = re.match(r"(\d{4})-", str(v))
            return int(m.group(1)) if m else None

        conds = dq[-1]["args"].get("conditions") or []
        date_vals = [v for c in conds if "日期" in str(c.get("field_name") or "")
                     for v in (c.get("value") or [])]
        assert date_vals, f"data_query 未带日期条件：{conds}"
        now_year = datetime.now().year
        bad = [v for v in date_vals if _year(v) != now_year]
        assert not bad, f"日期条件年份错误（模型手算时间戳回归点）：{bad}，应为 {now_year} 年"
        return f"工具链 {' → '.join(s['tool'] for s in r['steps'])}；日期条件 {date_vals} 年份正确"

    check("全貌 summary", t_summary)
    check("缺口 gaps", t_gaps)
    check("检索 search", t_search)
    check("条件查询 本月集成测试", t_query_type_month)
    check("条件查询 今日新提测", t_query_today)
    check("条件查询 进行中测试", t_query_doing)
    check("无条件现取 版本表", t_fetch_plain)
    check("SOP 提测流程", t_howto_submission)
    check("SOP 周报流程", t_howto_weekly)
    check("血缘 用例表上游", t_trace_upstream)
    check("血缘 功能表下游", t_trace_downstream)
    check("血缘 活动表双向", t_trace_both)
    check("任务清单 task_list", t_task_list)
    check("任务干跑 task_preview（G4）", t_task_preview)
    check("门禁 未登记 dataset 拒绝", t_gate_unknown_dataset)
    check("门禁 G6 freshness", t_gate_freshness)
    check("口述录入 ingest", t_ingest)
    if args.full:
        check("任务执行 task_run（G4 全链）", t_task_run)
        check("Agent 问答 /api/chat", t_chat)

    fails = [r for r in RESULTS if not r[1]]
    print(f"\ntest_demo_api: {'PASS' if not fails else 'FAIL'} "
          f"({len(RESULTS) - len(fails)} passed, {len(fails)} failed)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()

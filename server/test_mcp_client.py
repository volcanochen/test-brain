# -*- coding: utf-8 -*-
"""真实 MCP 客户端联调验证：stdio 启动 kb_mcp.py，逐个调用工具。

用法：python server/test_mcp_client.py
验收：介绍现状（kb.summary）+ 检索/追踪 + 真实口述录入（kb.ingest）全链路。
"""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 凭据走用户级环境变量（auth_ref: env://）。当前进程若缺（如老终端未继承），从注册表补齐。
if sys.platform == "win32":
    import winreg
    for _name in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
        if not os.environ.get(_name):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                    val, _ = winreg.QueryValueEx(k, _name)
                    os.environ[_name] = val
            except FileNotFoundError:
                pass


async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=[os.path.join(ROOT, "server", "kb_mcp.py")],
        cwd=ROOT,
        env={**os.environ},   # 凭据经环境变量注入（auth_ref: env://），必须透传给 server
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print(f"[1] 工具清单（{len(names)}）：{names}")
            assert "kb_summary" in names and "kb_ingest" in names, "工具注册不全"

            # 场景 A：介绍现状
            r = await session.call_tool("kb_summary", {})
            summary = json.loads(r.content[0].text)
            print(f"[2] kb_summary：条目={summary.get('total_entries')} 类型分布={summary.get('by_type')}")
            assert summary.get("total_entries", 0) >= 10, "条目数异常"

            r = await session.call_tool("kb_search", {"query": "测试用例", "type": ""})
            hits = json.loads(r.content[0].text)["hits"]
            print(f"[3] kb_search 命中 {len(hits)} 条：{[h['id'] for h in hits[:3]]}")
            assert hits, "search 无命中"

            r = await session.call_tool("kb_trace", {"id": "ds.dms.testcases", "direction": "both"})
            tr = json.loads(r.content[0].text)
            print(f"[4] kb_trace：paths={len(tr.get('paths', []))}")

            # 场景 B：真实口述录入（原文留档，不落盘实体）
            quote = ("联调验证口述：冒烟测试每天早上跑一轮，用例从 TMS 的冒烟套件里挑，"
                     "结果直接在 TMS 上看板里看。")
            r = await session.call_tool("kb_ingest", {"text": quote, "agent": "mcp-e2e"})
            ing = json.loads(r.content[0].text)
            print(f"[5] kb_ingest：intake_path={ing.get('intake_path')}")
            assert ing.get("intake_path") and os.path.exists(ing["intake_path"]), "原文留档失败"

            r = await session.call_tool("kb_gaps", {})
            gaps = json.loads(r.content[0].text)
            print(f"[6] kb_gaps：unknown={len(gaps.get('unknown_fields', []))} pending_edges={len(gaps.get('pending_inferred_edges', []))}")

            r = await session.call_tool("kb_lint", {})
            lint = json.loads(r.content[0].text)
            print(f"[7] kb_lint exit={lint['exit_code']}")
            assert lint["exit_code"] == 0, "lint 未通过"

            # 场景 C：M3 data.fetch 门禁与 adapter 注册
            r = await session.call_tool("adapter_list", {})
            adps = json.loads(r.content[0].text)["adapters"]
            print(f"[8] adapter_list：{[a['id'] for a in adps]}")
            assert len(adps) == 3, "adapter 声明不全"

            r = await session.call_tool("data_fetch", {"dataset_id": "ds.dms.testcases", "params": {"page_size": 2}})
            df = json.loads(r.content[0].text)
            n = len(df.get("result", {}).get("records", []))
            print(f"[9] data_fetch ds.dms.testcases：ok={df.get('ok')} records={n} "
                  f"detail={json.dumps(df, ensure_ascii=False)[:150] if not df.get('ok') else ''}")
            assert df.get("ok") and n > 0, "真实取数应成功（权限已开通）"

            # 场景 D：M4 task 引擎（G4：preview → run）
            r = await session.call_tool("task_list", {})
            tasks = json.loads(r.content[0].text)["tasks"]
            print(f"[10] task_list：{[t['id'] for t in tasks]}")

            r = await session.call_tool("task_run", {"id": "task.dms-dataset-snapshot", "params": {}})
            tr = json.loads(r.content[0].text)
            print(f"[11] task_run 无 token：denied={tr.get('denied')} reason={str(tr.get('reason'))[:50]}")
            assert tr.get("denied") and "G4" in str(tr.get("reason")), "G4 应拒绝缺 token 的 run"

            r = await session.call_tool("task_preview", {"id": "task.dms-dataset-snapshot", "params": {}})
            pv = json.loads(r.content[0].text)
            print(f"[12] task_preview：steps={len(pv.get('plan', []))} risks={len(pv.get('risks', []))}")
            token = pv["preview_token"]

            r = await session.call_tool("task_run", {"id": "task.dms-dataset-snapshot",
                                                     "params": {}, "preview_token": token})
            rr = json.loads(r.content[0].text)
            n_ok = sum(1 for s in rr.get("steps", []) if s.get("ok"))
            print(f"[13] task_run：ok={rr.get('ok')} steps_ok={n_ok}/{len(rr.get('steps', []))} "
                  f"detail={json.dumps(rr, ensure_ascii=False)[:300] if not rr.get('ok') else ''}")
            assert rr.get("ok") and n_ok == 9, "九表快照应全部成功"

    print("\nPASS：MCP stdio 全链路联调通过（介绍现状+录入留档+取数+任务执行+门禁）")


if __name__ == "__main__":
    asyncio.run(main())

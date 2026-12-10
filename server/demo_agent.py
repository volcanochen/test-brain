# -*- coding: utf-8 -*-
"""demo_agent —— 网页 Demo 的迷你 Agent（M4 演示用）。

接入本地 LM Studio（OpenAI 兼容 /v1/chat/completions + tools 工具调用），
Agent 循环：模型决定调用哪个 Test Brain 工具 → 服务端执行 → 回填结果 → 再思考，
直到给出最终回答。全程记录 steps（每次工具调用的名称/参数/结果摘要/耗时），
供前端做流水线可视化。

默认模型：zai-org/glm-4.7-flash（LM Studio 已加载的任一支持 tools 的模型均可）。
"""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

import kb_core  # noqa: E402
import kb_data  # noqa: E402
import kb_task  # noqa: E402

KB_DIR = Path(__file__).resolve().parent.parent / "kb"
LMSTUDIO = "http://localhost:1234/v1/chat/completions"
DEFAULT_MODEL = "qwen3.5-9b@q4_k_m"

SYSTEM = """你是 Test Brain 的问答 Agent。Test Brain 是一个"数据地图+流程地图"元数据库：
只存引用不存本体（P1），真实数据必须经 data_fetch / data_query / task 现取（禁止编造数据）。
今天是 {today}。回答"这个月/最近"类问题要基于当前日期计算时间范围。

工具选用时机：
- kb_summary：问全貌/有多少/总体情况
- kb_search / kb_get / kb_trace / kb_howto / kb_gaps：条目检索、详情、血缘、SOP、缺口
- data_schema：查 dataset 有哪些字段（字段名/类型/枚举）——**做条件查询前必须先调它确认字段名**
- data_query：按条件查真实记录（如按类型 is、按时间 isGreater）。conditions 的 field_name
  必须与 data_schema 返回的字段名完全一致；日期字段 value 传毫秒时间戳
- data_fetch：无条件地取最新几条看看
- task_list / task_preview / task_run：执行任务（run 前必须 preview 拿 token）
- kb_ingest：口述录入

硬规则：
① 回答中文、简洁；数字/清单必须来自工具返回，**没有查到的就说没查到，绝不编造**；
② 回答"列出 XX 测试活动"这类问题，严格按这个顺序执行（不要反复 kb_search）：
   第1步 data_schema(dataset_id="ds.dms.test-activities") 看字段名；
   第2步 data_query(dataset_id="ds.dms.test-activities", conditions=[类型过滤, 时间过滤])；
   第3步 直接用返回记录作答并注明来源 dataset；
③ 条件查询命中 0 条时如实说明，不要换条件超过 2 次；
④ kb_search 一次就够，搜索是为了找 dataset/source 的 id，不要重复搜索；
⑤ 被门禁拒绝（denied）就解释原因，不要重试超过 1 次。

示例：
用户：列出这个月提测的集成测试测试活动
你应依次调用：
  data_schema {"dataset_id": "ds.dms.test-activities"}
  → 从返回字段中确认类型字段与时间字段名
  data_query {"dataset_id": "ds.dms.test-activities", "conditions": [
      {"field_name": "<类型字段>", "operator": "is", "value": ["集成测试"]},
      {"field_name": "<时间字段>", "operator": "isGreater", "value": ["<本月1日的毫秒时间戳>"]},
      {"field_name": "<时间字段>", "operator": "isLess", "value": ["<下月1日的毫秒时间戳>"]}]}
  → 汇总返回记录回答（给出提测名称、时间等关键列）"""

def _system():
    import datetime
    return SYSTEM.replace("{today}", datetime.date.today().isoformat())


# ---------- 工具注册（OpenAI tools 格式 + 服务端执行器） ----------

TOOLS_SPEC = [
    {"type": "function", "function": {"name": "kb_summary", "description": "知识库全貌：条目数/类型分布/关系边/待确认边", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "kb_search", "description": "按关键词检索知识条目", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "kb_get", "description": "按 id 取条目完整记录", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}},
    {"type": "function", "function": {"name": "kb_trace", "description": "沿关系图做血缘/影响面追踪", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "direction": {"type": "string", "enum": ["upstream", "downstream", "both"]}}, "required": ["id"]}}},
    {"type": "function", "function": {"name": "kb_howto", "description": "按主题返回 SOP 引用链（怎么做）", "parameters": {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}}},
    {"type": "function", "function": {"name": "kb_gaps", "description": "列出待补字段与待确认推断边", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "data_fetch", "description": "经 adapter 现取真实数据（不落盘）。dataset_id 必须来自 kb", "parameters": {"type": "object", "properties": {"dataset_id": {"type": "string"}, "page_size": {"type": "integer"}}, "required": ["dataset_id"]}}},
    {"type": "function", "function": {"name": "task_list", "description": "列出可执行任务模板", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "task_preview", "description": "干跑任务，返回 preview_token（run 前必调）", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}},
    {"type": "function", "function": {"name": "task_run", "description": "执行任务（需 preview_token）", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "preview_token": {"type": "string"}}, "required": ["id", "preview_token"]}}},
    {"type": "function", "function": {"name": "data_schema", "description": "查看 dataset 的字段清单（字段名/类型/枚举），用于确定过滤条件里的准确字段名。查数据前如果不确定字段名，先调这个", "parameters": {"type": "object", "properties": {"dataset_id": {"type": "string"}}, "required": ["dataset_id"]}}},
    {"type": "function", "function": {"name": "data_query", "description": "按条件查询 dataset 的真实记录（支持字段过滤）。conditions 每项含 field_name、operator(is/contains/isGreater/isLess/isEmpty/isNotEmpty)、value 数组", "parameters": {"type": "object", "properties": {"dataset_id": {"type": "string"}, "conditions": {"type": "array", "items": {"type": "object", "properties": {"field_name": {"type": "string"}, "operator": {"type": "string"}, "value": {"type": "array"}}}}, "conjunction": {"type": "string", "enum": ["and", "or"]}, "page_size": {"type": "integer"}}, "required": ["dataset_id", "conditions"]}}},
]


def _exec_tool(name: str, args: dict) -> dict:
    """服务端执行工具，返回统一 {ok, data|error|reason}。"""
    try:
        if name == "kb_summary":
            return {"ok": True, "data": kb_core.kb_summary(kb_dir=KB_DIR)}
        if name == "kb_search":
            return {"ok": True, "data": kb_core.kb_search(args["query"], kb_dir=KB_DIR)}
        if name == "kb_get":
            return {"ok": True, "data": kb_core.kb_get(args["id"], kb_dir=KB_DIR)}
        if name == "kb_trace":
            return {"ok": True, "data": kb_core.kb_trace(args["id"], args.get("direction", "both"), kb_dir=KB_DIR)}
        if name == "kb_howto":
            return {"ok": True, "data": kb_core.kb_howto(args["topic"], kb_dir=KB_DIR)}
        if name == "kb_gaps":
            return {"ok": True, "data": kb_core.kb_gaps(kb_dir=KB_DIR)}
        if name == "data_fetch":
            r = kb_data.data_fetch(args["dataset_id"], {"page_size": args.get("page_size", 5)},
                                   agent="demo-agent", kb_dir=KB_DIR)
            res = dict(r["result"])
            if "records" in res:  # 只回摘要，不把全部数据塞给模型
                res["records"] = res["records"][:3]
            return {"ok": True, "data": {"dataset": r["dataset"], "result": res}}
        if name == "data_schema":
            src = kb_core.load_entries(KB_DIR).get(args["dataset_id"])
            if not src or src["_type"] != "dataset":
                return {"ok": False, "error": f"dataset 不存在：{args.get('dataset_id')}"}
            fields = [{"field": f.get("field"), "type": f.get("type"),
                       "enum": f.get("enum")} for f in (src.get("schema_summary") or [])]
            return {"ok": True, "data": {"dataset": args["dataset_id"], "fields": fields}}
        if name == "data_query":
            r = kb_data.data_fetch(args["dataset_id"], {
                "fetch_action": "feishu_base_search_records",
                "conditions": args.get("conditions", []),
                "conjunction": args.get("conjunction", "and"),
                "page_size": args.get("page_size", 20)}, agent="demo-agent", kb_dir=KB_DIR)
            res = dict(r["result"])
            recs = res.get("records") or []
            res["records"] = recs[:10]
            return {"ok": True, "data": {"dataset": r["dataset"], "result": res}}
        if name == "task_list":
            return {"ok": True, "data": kb_task.task_list(kb_dir=KB_DIR)}
        if name == "task_preview":
            return {"ok": True, "data": kb_task.task_preview(args["id"], agent="demo-agent", kb_dir=KB_DIR)}
        if name == "task_run":
            return {"ok": True, "data": kb_task.task_run(args["id"], {}, args["preview_token"],
                                                         agent="demo-agent", kb_dir=KB_DIR)}
        if name == "kb_ingest":
            return {"ok": True, "data": kb_core.kb_ingest(args["text"], agent="demo-agent", kb_dir=KB_DIR)}
        return {"ok": False, "error": f"未知工具：{name}"}
    except (kb_data.FetchDenied, kb_task.TaskDenied) as e:
        return {"ok": False, "denied": True, "reason": str(e)}
    except kb_core.KbError as e:
        return {"ok": False, "error": str(e)}


def _chat_url(base):
    """兼容两种写法：完整 endpoint（.../v1/chat/completions）或 API 根（.../v1）。"""
    url = base or LMSTUDIO
    if not url.endswith("/chat/completions"):
        url = url.rstrip("/") + "/chat/completions"
    return url


def _llm(messages, model, base=None):
    payload = json.dumps({"model": model, "messages": messages,
                          "tools": TOOLS_SPEC, "temperature": 0.3}).encode("utf-8")
    req = urllib.request.Request(_chat_url(base), data=payload, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"模型 API 返回 {e.code}：{detail}")
    if "choices" not in data:
        raise RuntimeError(f"模型 API 未返回 choices，原始响应：{json.dumps(data, ensure_ascii=False)[:300]}")
    return data


def chat(question: str, model: str = DEFAULT_MODEL, base: str | None = None) -> dict:
    """Agent 主循环。base 可覆盖 LM Studio 地址（OpenAI 兼容 /chat/completions 完整 URL）。"""
    msgs = [{"role": "system", "content": _system()}, {"role": "user", "content": question}]
    steps = []
    for _ in range(8):  # 最多 8 轮工具循环
        t0 = time.time()
        resp = _llm(msgs, model, base)
        msg = resp["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"answer": msg.get("content", "（模型未返回内容）"),
                    "steps": steps, "rounds": len(steps)}
        msgs.append(msg)
        for c in calls:
            fn, args = c["function"]["name"], json.loads(c["function"].get("arguments") or "{}")
            result = _exec_tool(fn, args)
            ms = int((time.time() - t0) * 1000)
            steps.append({"tool": fn, "args": args, "ms": ms,
                          "ok": result.get("ok", False),
                          "denied": result.get("denied", False),
                          "summary": _summarize(fn, result),
                          "raw": result})
            msgs.append({"role": "tool", "tool_call_id": c["id"],
                         "content": json.dumps(result, ensure_ascii=False, default=str)[:4000]})
    # 达到轮次上限：强制无工具收尾，让模型基于已收集的结果作答
    msgs.append({"role": "user", "content": "请基于以上工具返回的结果直接给出最终回答，不要再调用工具。"})
    resp = _llm_plain(msgs, model, base)
    return {"answer": resp, "steps": steps, "rounds": len(steps)}


def _llm_plain(messages, model, base=None):
    payload = json.dumps({"model": model, "messages": messages,
                          "temperature": 0.3}).encode("utf-8")
    req = urllib.request.Request(_chat_url(base), data=payload, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"].get("content", "")
    except Exception as e:
        return f"（生成回答失败：{e}）"


def _summarize(fn: str, r: dict) -> str:
    """一步 human-readable 摘要（前端节点直接显示）。"""
    if not r.get("ok"):
        return r.get("reason") or r.get("error") or "失败"
    d = r.get("data", {})
    if fn == "kb_summary":
        return f"{d['total_entries']} 条目 / {d['total_edges']} 边 / 待确认 {d['pending_inferred_edges']}"
    if fn == "kb_search":
        hits = [h["id"] for h in d][:5]
        return f"命中 {len(d)} 条：{', '.join(hits) or '无'}"
    if fn == "kb_get":
        return f"取到条目：{d.get('name', d.get('id'))}"
    if fn == "kb_trace":
        return f"追踪到 {len(d.get('paths', []))} 条路径"
    if fn == "kb_howto":
        return f"返回 {len(d.get('chain', []))} 条流程链"
    if fn == "kb_gaps":
        return f"unknown 字段 {len(d.get('unknown_fields', []))} 个 / 待确认边 {len(d.get('pending_inferred_edges', []))} 条"
    if fn == "data_fetch":
        return f"取回 {len(d['result'].get('records', []))} 条真实记录"
    if fn == "data_schema":
        return f"字段 {len(d.get('fields', []))} 个：{', '.join(f['field'] for f in d.get('fields', [])[:8])}"
    if fn == "data_query":
        res = d.get("result", {})
        return f"条件查询命中 {res.get('matched_total', len(res.get('records', [])))} 条（返回前 {len(res.get('records', []))} 条）"
    if fn == "task_list":
        return f"共 {len(d)} 个任务模板"
    if fn == "task_preview":
        return f"干跑 {len(d.get('plan', []))} 步，token 已签发"
    if fn == "task_run":
        okn = sum(1 for s in d.get("steps", []) if s.get("ok"))
        return f"执行 {okn}/{len(d.get('steps', []))} 步成功"
    if fn == "kb_ingest":
        return f"原文留档 {Path(d['intake_path']).name}"
    return "完成"

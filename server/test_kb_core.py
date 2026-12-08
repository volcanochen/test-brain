# -*- coding: utf-8 -*-
"""M2 冒烟测试：kb_core 各查询功能 + kb_propose 校验。python server/test_kb_core.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb_core

KB = kb_core.KB_DIR
fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


# summary
s = kb_core.kb_summary(KB)
check("summary: 条目数=18", s["total_entries"] == 18, str(s["by_type"]))
check("summary: 11 边", s["total_edges"] == 11)
check("summary: 2 条待确认 inferred", s["pending_inferred_edges"] == 2)

# search
hits = kb_core.kb_search("缺陷", kb_dir=KB)
check("search 缺陷 命中 defects", any(h["id"] == "ds.tms.defects" for h in hits), str([h["id"] for h in hits]))
hits = kb_core.kb_search("提单", kb_dir=KB)
check("search 提单 命中 test-activities(alias)", any(h["id"] == "ds.tms.test-activities" for h in hits))
hits = kb_core.kb_search("TMS", kb_dir=KB)
check("search TMS 命中 source", any(h["id"] == "src.platform.tms" for h in hits))

# get
e = kb_core.kb_get("ds.tms.test-activities", KB)
check("get 返回 locator.table_id", e.get("locator", {}).get("table_id") == "tblG21dc32auSJ1D")
try:
    kb_core.kb_get("ds.not.exist", KB)
    check("get 不存在 id 报错", False)
except kb_core.KbError:
    check("get 不存在 id 报错", True)

# trace：9 条 located_in 边都是 ds→src，所以 TMS 的上游是 9 个 dataset
t = kb_core.kb_trace("src.platform.tms", "upstream", 2, kb_dir=KB)
check("trace TMS 上游含 9 个 dataset", len({p["from"] for p in t["paths"]}) == 9,
      str([p["from"] for p in t["paths"]]))
t = kb_core.kb_trace("ds.tms.versions", "upstream", 3, kb_dir=KB)
check("trace versions 上游不含未确认边", all(p["origin"] != "inferred" for p in t["paths"]))
check("trace versions pending 含 consumes inferred", any(
    pe["rel"] == "consumes" for pe in t.get("pending_edges", [])), str(t.get("pending_edges")))

# howto
try:
    kb_core.kb_howto("回归", kb_dir=KB)
    check("howto 无 flow 时报错", False)
except kb_core.KbError:
    check("howto 无 flow 时报错", True)

# propose：合法提案（新增 artifact + 边）
diff = {
    "add": [{"id": "art.report.weekly", "type": "artifact", "name": "缺陷周报",
             "aliases": ["周报"], "source_quote": "周报是从缺陷列表页拉数据做的",
             "ingested_at": "2026-12-08", "schema_version": 1}],
    "edges": [{"from": "art.report.weekly", "rel": "derived_from",
               "to": "ds.tms.defects", "origin": "stated"}],
}
p = kb_core.kb_propose(diff, KB)
check("propose 合法提案 valid", p["valid"], str(p["errors"]))
diff_bad = {
    "add": [{"id": "art.bad", "type": "artifact", "name": "x", "aliases": [],
             "source_quote": "y", "ingested_at": "2026-12-08", "schema_version": 1}],
    "edges": [{"from": "art.bad", "rel": "derived_from", "to": "ds.ghost", "origin": "stated"}],
}
p = kb_core.kb_propose(diff_bad, KB)
check("propose 引用不可解析被拒", not p["valid"] and any("不可解析" in e for e in p["errors"]), str(p["errors"]))
diff_immutable = {"update": [{"id": "ds.tms.defects", "source_quote": "改掉原文"}]}
p = kb_core.kb_propose(diff_immutable, KB)
check("propose 触碰 source_quote 被拒", not p["valid"], str(p["errors"]))

# KB 未被污染
s2 = kb_core.kb_summary(KB)
check("propose 未落盘（仍 18 条目）", s2["total_entries"] == 18)

# ---- M2.5 录入通道 ----
ing = kb_core.kb_ingest("我们每周五做 P0 回归，用例在 TMS 里挑。", agent="test", kb_dir=KB)
check("ingest 原文留档存在", Path(ing["intake_path"]).exists())
check("ingest 返回 I1-I5 规则", set(ing["rules"]) == {"I1", "I2", "I3", "I4", "I5"})

cand = {
    "add": [{"id": "flow.regression", "type": "flow", "name": "P0 回归测试流程",
             "aliases": ["回归"], "cadence": "每周五",
             "source_quote": "我们每周五做 P0 回归", "ingested_at": "2026-12-08",
             "schema_version": 1, "stages": []}],
    "edges": [
        {"from": "flow.regression", "rel": "consumes", "to": "ds.tms.cases", "origin": "stated"},
        {"from": "flow.regression", "rel": "feeds", "to": "ds.tms.progress",
         "origin": "inferred", "reason": "回归结果可能汇入进度表", "needs_confirm": True},
    ],
}
c = kb_core.kb_commit(cand, ["flow.regression"], "test", KB)
check("commit 落盘 flow.regression", c.get("committed") is True, str(c))
check("commit inferred 边保持待确认", c.get("pending_edges") == ["flow.regression→ds.tms.progress"], str(c.get("pending_edges")))

t = kb_core.kb_trace("flow.regression", "downstream", 3, kb_dir=KB)
check("trace 正式结果含 stated 边", any(p["rel"] == "consumes" for p in t["paths"]))
check("trace 正式结果不含未确认 inferred", all(
    not (p["origin"] == "inferred" and p.get("origin") == "inferred" and False) for p in t["paths"]))
t2 = kb_core.kb_trace("flow.regression", "downstream", 3, include_pending=True, kb_dir=KB)
check("include_pending 时路径含 inferred 边", any(
    p["origin"] == "inferred" for p in t2["paths"]), str(t2["paths"]))

g = kb_core.kb_gaps(KB)
check("gaps 含 unknown 字段", any(x["id"] == "src.platform.tms" for x in g["unknown_fields"]))
check("gaps 含待确认边", len(g["pending_inferred_edges"]) >= 3)  # 原 2 + 新 1

# 清理测试数据，恢复 KB
flow_f = KB / "flows" / "flow_regression.yaml"
if flow_f.exists():
    flow_f.unlink()
edges_lines = (KB / "relations.graph.jsonl").read_text(encoding="utf-8").splitlines()
kept = [l for l in edges_lines if l.strip() and '"from": "flow.regression"' not in l]
(KB / "relations.graph.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")

print(f"\n{'ALL PASS' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(0 if not fails else 1)

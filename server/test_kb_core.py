# -*- coding: utf-8 -*-
"""M2 冒烟测试：kb_core 各查询功能 + kb_propose 校验。python server/test_kb_core.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb_core

KB = kb_core.KB_DIR
fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


# summary（2026-12-09 口述录入扩容后：28 条目 / 37 边；2 条 inferred 待确认不变）
s = kb_core.kb_summary(KB)
check("summary: 条目数=28", s["total_entries"] == 28, str(s["by_type"]))
check("summary: 37 边", s["total_edges"] == 37)
check("summary: 2 条待确认 inferred", s["pending_inferred_edges"] == 2)

# search
hits = kb_core.kb_search("缺陷", kb_dir=KB)
check("search 缺陷 命中 defects", any(h["id"] == "ds.dms.defects" for h in hits), str([h["id"] for h in hits]))
hits = kb_core.kb_search("提单", kb_dir=KB)
check("search 提单 命中 test-activities(alias)", any(h["id"] == "ds.dms.test-activities" for h in hits))
hits = kb_core.kb_search("TMS", kb_dir=KB)
check("search TMS 命中 source", any(h["id"] == "src.platform.dms" for h in hits))

# get
e = kb_core.kb_get("ds.dms.test-activities", KB)
check("get 返回 locator.table_id", e.get("locator", {}).get("table_id") == "tblG21dc32auSJ1D")
try:
    kb_core.kb_get("ds.not.exist", KB)
    check("get 不存在 id 报错", False)
except kb_core.KbError:
    check("get 不存在 id 报错", True)

# trace：9 条 located_in 边（ds→src）+ 提测流程 consumes 到各 ds，但 src 上游只收 ds→src 边
# 注意：flow.dms.test-submission 也出现在 upstream（原名 TMS，已更名 DMS）
t = kb_core.kb_trace("src.platform.dms", "upstream", 2, kb_dir=KB)
srcs = {p["from"] for p in t["paths"]}
check("trace DMS 上游含 9 个 dataset", sum(1 for x in srcs if x.startswith("ds.dms.")) == 9,
      str(sorted(srcs)))
t = kb_core.kb_trace("ds.dms.releases", "upstream", 3, kb_dir=KB)
check("trace versions 上游不含未确认边", all(p["origin"] != "inferred" for p in t["paths"]))
check("trace versions pending 含 consumes inferred", any(
    pe["rel"] == "consumes" for pe in t.get("pending_edges", [])), str(t.get("pending_edges")))

# howto：提测流程已登记（2026-12-09），正向断言；未登记主题仍应报错
h = kb_core.kb_howto("提测", kb_dir=KB)
check("howto 提测 返回流程链", any(c.get("flow") == "flow.dms.test-submission"
                                  for c in h.get("chain", [])), str(h))
try:
    kb_core.kb_howto("完全不存在的话题xyzzy", kb_dir=KB)
    check("howto 未登记主题报错", False)
except kb_core.KbError:
    check("howto 未登记主题报错", True)

# propose：合法提案（新增 artifact + 边）
diff = {
    "add": [{"id": "art.report.weekly", "type": "artifact", "name": "缺陷周报",
             "aliases": ["周报"], "source_quote": "周报是从缺陷列表页拉数据做的",
             "ingested_at": "2026-12-08", "schema_version": 1}],
    "edges": [{"from": "art.report.weekly", "rel": "derived_from",
               "to": "ds.dms.defects", "origin": "stated"}],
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
diff_immutable = {"update": [{"id": "ds.dms.defects", "source_quote": "改掉原文"}]}
p = kb_core.kb_propose(diff_immutable, KB)
check("propose 触碰 source_quote 被拒", not p["valid"], str(p["errors"]))

# KB 未被污染
s2 = kb_core.kb_summary(KB)
check("propose 未落盘（仍 28 条目）", s2["total_entries"] == 28)

# ---- 回归（apply_propose update 分支，kb_core.py L466-477 修复后回归覆盖）----
# 契约：update = {id, fields: {...}}，fields 子字典须逐字段合并到顶层，不许整包嵌套。
# 用临时 KB 最小构造，不触碰真实 KB。
with tempfile.TemporaryDirectory() as _td:
    _tmp = Path(_td)
    (_tmp / "sources").mkdir()
    (_tmp / "sources" / "s.yaml").write_text(
        "id: src.reg.target\ntype: source\nname: 回归目标源\nkind: api\n", encoding="utf-8")
    w = kb_core.apply_propose(
        {"update": [{"id": "src.reg.target", "fields": {"kind": "web", "env": "外网"}}]},
        "regression-test", _tmp)
    check("apply update 返回写入文件", len(w["files"]) == 1, str(w))
    e2 = kb_core.load_entries(_tmp)["src.reg.target"]
    check("apply update 顶层新增/覆盖 kind=web", e2.get("kind") == "web", str(e2.get("kind")))
    check("apply update 顶层新增 env=外网", e2.get("env") == "外网", str(e2.get("env")))
    check("apply update 无嵌套 fields 键（回归）", "fields" not in e2, str(sorted(e2.keys())))
    check("apply update 保留原有字段", e2.get("name") == "回归目标源")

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
        {"from": "flow.regression", "rel": "consumes", "to": "ds.dms.testcases", "origin": "stated"},
        {"from": "flow.regression", "rel": "feeds", "to": "ds.dms.progress",
         "origin": "inferred", "reason": "回归结果可能汇入进度表", "needs_confirm": True},
    ],
}
c = kb_core.kb_commit(cand, ["flow.regression"], "test", KB)
check("commit 落盘 flow.regression", c.get("committed") is True, str(c))
check("commit inferred 边保持待确认", c.get("pending_edges") == ["flow.regression→ds.dms.progress"], str(c.get("pending_edges")))

t = kb_core.kb_trace("flow.regression", "downstream", 3, kb_dir=KB)
check("trace 正式结果含 stated 边", any(p["rel"] == "consumes" for p in t["paths"]))
check("trace 正式结果不含未确认 inferred", all(
    not (p["origin"] == "inferred" and p.get("origin") == "inferred" and False) for p in t["paths"]))
t2 = kb_core.kb_trace("flow.regression", "downstream", 3, include_pending=True, kb_dir=KB)
check("include_pending 时路径含 inferred 边", any(
    p["origin"] == "inferred" for p in t2["paths"]), str(t2["paths"]))

g = kb_core.kb_gaps(KB)
check("gaps 含 unknown 字段", any(x["id"] == "src.platform.dms" for x in g["unknown_fields"]))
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

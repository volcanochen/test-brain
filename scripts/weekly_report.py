# -*- coding: utf-8 -*-
"""临时脚本：按 flow.dms.weekly-report 生成测试组周报（只读，不落盘）。"""
import datetime
import re
import sys
import time

sys.path.insert(0, r"C:\VOLCANO\myws\test_brain\adapters")
import adp_feishu_base as a  # noqa: E402

BASE = "NkYnbKGkEaVy8FsGhuncLlzUnVd"
TBL = {"progress": "tblA7VRmq10qb6Ow", "tasks": "tblRGxsznqwQE2mb", "act": "tblG21dc32auSJ1D"}


def ft(v):
    if isinstance(v, list):
        return " ".join(ft(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or "")
    return str(v or "")


def fetch(key):
    # 飞书偶发静默空返回（限流/权限过滤），重试兜底
    for attempt in range(4):
        r = a.feishu_base_list_records({"base_token": BASE, "table_id": TBL[key], "page_size": 500}, {})
        if r.get("records"):
            break
        time.sleep(2 * (attempt + 1))
    recs, pt = r["records"], r.get("page_token")
    while r.get("has_more") and pt:
        r = a.feishu_base_list_records({"base_token": BASE, "table_id": TBL[key],
                                        "page_size": 500, "page_token": pt}, {})
        if not r.get("records") and not r.get("has_more"):
            break
        recs += r["records"]
        pt = r.get("page_token")
    return recs


# 步骤 1：进度表筛本周（周一~周日），按任务名分组
today = datetime.date.today()
mon = today - datetime.timedelta(days=today.weekday())
sun = mon + datetime.timedelta(days=6)
print(f"# 本周区间: {mon} ~ {sun}")
prog = fetch("progress")
week = []
for rec in prog:
    f = rec.get("fields") or {}
    t = f.get("时间")
    ms = t.get("value") if isinstance(t, dict) else t
    if ms is None:
        continue
    try:
        d = datetime.datetime.fromtimestamp(float(ms) / 1000).date()
    except (TypeError, ValueError):
        continue
    if mon <= d <= sun:
        task_names = ft(f.get("任务名")).strip() or "(未关联任务)"
        # 进度表「任务表」link 字段直接指向任务记录，比名字匹配可靠
        tl = f.get("任务表")
        t_rid = (tl[0].get("record_ids") or [None])[0] if isinstance(tl, list) and tl and isinstance(tl[0], dict) else None
        week.append({"date": d, "task": task_names, "task_rid": t_rid, "thing": ft(f.get("事")).strip(),
                     "effect": ft(f.get("效果/原因")).strip(), "person": ft(f.get("人")).strip(),
                     "hours": ft(f.get("工作量/小时")).strip()})
print(f"# 本周进度记录: {len(week)} 条")

groups = {}
for w in week:
    groups.setdefault(w["task"], []).append(w)

# 步骤 2：每任务一句话（事+效果归并）
one_liners = {}
for task, items in groups.items():
    things = "; ".join(dict.fromkeys(x["thing"] for x in items if x["thing"]))[:120]
    effects = "; ".join(dict.fromkeys(x["effect"] for x in items if x["effect"]))[:120]
    hours = sum(float(x["hours"]) for x in items if re.match(r"^\d+(\.\d+)?$", x["hours"]))
    one_liners[task] = f"({hours:.1f}h) {things}" + (f" —— {effects}" if effects else "")

# 步骤 3：提测单专项——只针对本周进度涉及的任务：
# 进度(任务名) -> 任务表(按任务名匹配) -> 关联测试活动单号 -> 活动表(UID/提测类型)
tasks = fetch("tasks")
act = fetch("act")
act_by_rec = {}
for rec in act:
    act_by_rec[rec["record_id"]] = rec

task_by_rid = {rec["record_id"]: rec for rec in tasks}

ta_map = {}  # (产品, 提测类型) -> {状态: [UID]}
seen_acts = set()
matched_tasks = set()  # 成功关联到提测单的任务名
for task_name, items in groups.items():  # 只遍历本周进度涉及的任务
    # 优先用进度记录里的「任务表」link record_id 定位任务，退化到名字匹配
    rec = None
    for w in items:
        if w.get("task_rid"):
            rec = task_by_rid.get(w["task_rid"])
            if rec:
                break
    if rec is None:
        # 名字匹配兜底：括号/空格归一化
        def norm(s):
            return re.sub(r"[\s（）()]", "", s)
        for r_ in tasks:
            if norm(ft((r_.get("fields") or {}).get("任务名"))) == norm(task_name):
                rec = r_
                break
    if not rec:
        continue
    f = rec.get("fields") or {}
    status = ft(f.get("状态")).strip()
    links = f.get("关联测试活动单号")
    if not links:
        continue
    for lk in (links if isinstance(links, list) else [links]):
        rid = (lk.get("record_ids") or [None])[0] if isinstance(lk, dict) else None
        arec = act_by_rec.get(rid)
        if not arec:
            continue
        matched_tasks.add(task_name)  # 只要有 TA 链接就算关联（与 UID 去重无关）
        af = arec.get("fields") or {}
        uid = ft(af.get("测试UID")).strip() or ft(af.get("UID")).strip()
        if not uid or uid in seen_acts:
            continue
        seen_acts.add(uid)
        atype = ft(af.get("提测类型")).strip() or "未分类"
        # 提测单条目表达格式：PH_TA_XXX (测试对象名称)——「测试对象名称」本身含英文缩写+版本号
        prod = ft(af.get("测试对象名称")).strip() or ft(af.get("测试产品名称")).strip() or "(对象名空)"
        ta_map.setdefault((prod, atype), {}).setdefault(status, []).append(uid)

print(f"\n===== 步骤3：本周任务关联的提测单（去重后 {len(seen_acts)} 单） =====")
for (prod, atype), st in sorted(ta_map.items()):
    done = st.get("已完成", [])
    doing = [s for s in st if s not in ("已完成",)]
    print(f"{prod} {atype}: 完成={done} 其他状态={[(s, st[s]) for s in doing]}")

# 步骤 4：输出周报文本
print("\n===== 周报文本 =====")
print(f"测试组周报（{mon} ~ {sun}）\n")
print("一、本周提测单进展")
# 按提测类型分组：提测单条目表达格式 PH_TA_XXX (测试对象名称)，测试对象名称本身含英文缩写+版本号
def ta_label(uid, prod):
    return f"{uid} ({prod})"

by_type = {}
for (prod, atype), st in ta_map.items():
    for s, uids in st.items():
        for uid in uids:
            by_type.setdefault((atype, s), []).append(ta_label(uid, prod))
ta_summary = "；".join(
    f"{'完成' if s == '已完成' else s}{atype} " + ", ".join(by_type[(atype, s)])
    for (atype, s) in sorted(by_type)) + "；"
ta_total = sum(len(v) for v in by_type.values())

# 未关联 TA 的任务：状态前缀 + 任务名（编号列表项）
STATUS_WORD = {"已完成": "完成", "进行中": "进行中", "未开始": "未开始", "暂停": "暂停"}
no_ta = [t for t in sorted(groups) if t not in matched_tasks]
task_status_word = {}
for t in no_ta:
    for w in groups[t]:
        if w.get("task_rid") and task_by_rid.get(w["task_rid"]):
            task_status_word[t] = STATUS_WORD.get(
                ft((task_by_rid[w["task_rid"]].get("fields") or {}).get("状态")).strip(),
                ft((task_by_rid[w["task_rid"]].get("fields") or {}).get("状态")).strip() or "进行中")
            break
    task_status_word.setdefault(t, "进行中")

# ===== 最终周报（模版：本周 + 编号列表） =====
print("\n===== 周报文本 =====")
print(f"本周：")
n = 1
print(f"{n}. {ta_summary}共 {ta_total} 单全部完成" if all(
    s == "已完成" for (_, s) in by_type) else f"{n}. {ta_summary}")
for t in no_ta:
    n += 1
    print(f"{n}. {task_status_word[t]}{t}")

"""
match_resolver 单元测试 —— 不依赖 pytest / 数据库 / LLM。
直接运行: python3 test_match_resolver.py
"""
import sys, os
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from match_resolver import resolve_matches, compute_new_time, build_speech

# ---- 迷你断言框架 ----
_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond:
        _p += 1; print(f"  OK {name}")
    else:
        _f += 1; print(f"  FAIL {name}")

def assert_eq(name, a, b):
    ok = a == b
    global _p, _f
    if ok:
        _p += 1; print(f"  OK {name}")
    else:
        _f += 1; print(f"  FAIL {name}: {a!r} != {b!r}")

TODAY = datetime(2026, 5, 30)  # 固定今天为 2026-05-30

# ---- 共享假数据 ----
EVENTS_ONE = [
    {"id": 1, "title": "开会", "event_date": "2026-05-31", "event_time": "09:00"},
]
EVENTS_MANY = [
    {"id": 1, "title": "部门开会", "event_date": "2026-05-31", "event_time": "09:00"},
    {"id": 2, "title": "午饭",     "event_date": "2026-05-31", "event_time": "12:00"},
    {"id": 3, "title": "羽毛球",   "event_date": "2026-05-31", "event_time": "19:00"},
]
EVENTS_MANY_SAME = [
    {"id": 1, "title": "部门开会",   "event_date": "2026-05-31", "event_time": "09:00"},
    {"id": 2, "title": "全体开会",   "event_date": "2026-05-31", "event_time": "09:00"},
]
EVENTS_EMPTY = []

print("=== match_resolver 单元测试 ===\n")

# ═══════════════════════════════════════════════════════════════════════
# 一、resolve_matches — delete 场景
# ═══════════════════════════════════════════════════════════════════════
print("── 1. delete: 空标题 + 多条事件 → batch_confirm_delete ──")
r = resolve_matches(EVENTS_MANY, "", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = batch_confirm_delete", r["action"], "batch_confirm_delete")
assert_eq("candidates count = 3", len(r["candidates"]), 3)
check("candidates 按时间排序", r["candidates"][0]["event_time"] == "09:00")

print("── 2. delete: 空标题 + 单条事件 → confirm_delete ──")
r = resolve_matches(EVENTS_ONE, "", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = confirm_delete", r["action"], "confirm_delete")
check("event 存在", r.get("event") is not None)
check("event id = 1", r["event"]["id"] == 1)

print("── 3. delete: 空标题 + 无事件 → not_found ──")
r = resolve_matches(EVENTS_EMPTY, "", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = not_found", r["action"], "not_found")

print("── 4. delete: 有标题 + 单条模糊匹配 → confirm_delete ──")
r = resolve_matches(EVENTS_MANY, "开会", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = confirm_delete", r["action"], "confirm_delete")
check("匹配到 部门开会", r["event"]["title"] == "部门开会")

print("── 5. delete: 有标题 + 多条模糊匹配 → disambiguate_delete ──")
r = resolve_matches(EVENTS_MANY_SAME, "开会", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = disambiguate_delete", r["action"], "disambiguate_delete")
check("candidates >= 2", len(r["candidates"]) >= 2)

print("── 6. delete: 有标题 + 无匹配 → not_found ──")
r = resolve_matches(EVENTS_MANY, "看医生", "delete", TODAY, date_str="2026-05-31")
assert_eq("action = not_found", r["action"], "not_found")

print("── 7. delete: 子串包含匹配（\"开会\" in \"部门开会\"）──")
r = resolve_matches(EVENTS_MANY, "开会", "delete", TODAY, date_str="2026-05-31")
check("通过子串包含命中", r["action"] == "confirm_delete")

print("── 8. delete: SequenceMatcher 模糊匹配（\"演会\" ≈ \"开会\"）──")
events_special = [{"id": 10, "title": "开会", "event_date": "2026-05-31", "event_time": "10:00"}]
r = resolve_matches(events_special, "开演", "delete", TODAY, date_str="2026-05-31")
# "开演" vs "开会" SequenceMatcher.ratio ≈ 0.5, should pass 0.4 threshold
check("SequenceMatcher 模糊命中", r["action"] == "confirm_delete")

# ═══════════════════════════════════════════════════════════════════════
# 二、resolve_matches — update 场景
# ═══════════════════════════════════════════════════════════════════════
print("\n── 9. update: 空标题 + 多条事件 → batch_confirm_update ──")
r = resolve_matches(EVENTS_MANY, "", "update", TODAY, date_str="2026-05-31",
                    new_date="2026-06-01", new_time="10:00", update_kw="改到")
assert_eq("action = batch_confirm_update", r["action"], "batch_confirm_update")
check("candidates 包含 new_date", all("new_date" in c for c in r["candidates"]))

print("── 10. update: 有标题 + 单条匹配 → confirm_update ──")
r = resolve_matches(EVENTS_MANY, "开会", "update", TODAY, date_str="2026-05-31",
                    new_date="2026-06-01", new_time="14:00", update_kw="改到")
assert_eq("action = confirm_update", r["action"], "confirm_update")
check("new_date 存在", r.get("new_date") is not None)
check("new_time 存在", r.get("new_time") is not None)

print("── 11. update: 有标题 + 多条匹配 → disambiguate_update ──")
r = resolve_matches(EVENTS_MANY_SAME, "开会", "update", TODAY, date_str="2026-05-31",
                    new_date="2026-06-01", update_kw="改到")
assert_eq("action = disambiguate_update", r["action"], "disambiguate_update")
check("所有候选含 new_date", all("new_date" in c for c in r["candidates"]))

print("── 12. update: 相对时间偏移（推迟）──")
# 用多个事件强制 batch 模式，测试相对时间偏移
r = resolve_matches(EVENTS_MANY, "", "update", TODAY, date_str="2026-05-31",
                    delta_minutes=60, update_kw="推迟")
# 原时间 09:00 + 60min = 10:00
check("new_time = 10:00", r["candidates"][0]["new_time"] == "10:00")
check("new_date 不变", r["candidates"][0]["new_date"] == "2026-05-31")

print("── 13. update: 单事件相对时间偏移（提前，confirm 模式）──")
r = resolve_matches(EVENTS_ONE, "", "update", TODAY, date_str="2026-05-31",
                    delta_minutes=30, update_kw="提前")
check("confirm模式 new_time = 08:30", r.get("new_time") == "08:30")
check("confirm模式 new_date 不变", r.get("new_date") == "2026-05-31")

# ═══════════════════════════════════════════════════════════════════════
# 三、compute_new_time 独立测试
# ═══════════════════════════════════════════════════════════════════════
print("\n── 14. compute_new_time ──")
ev = {"event_date": "2026-05-31", "event_time": "09:00"}
r = compute_new_time(ev, new_date=None, new_time=None, keyword=None, delta_minutes=None)
check("无参数时沿用原值", r == {"event_date": "2026-05-31", "event_time": "09:00"})

r = compute_new_time(ev, new_date="2026-06-01", new_time="14:00", keyword=None, delta_minutes=None)
check("绝对模式", r == {"event_date": "2026-06-01", "event_time": "14:00"})

r = compute_new_time(ev, new_date=None, new_time="14:00", keyword=None, delta_minutes=None)
check("只改时间保持日期", r == {"event_date": "2026-05-31", "event_time": "14:00"})

# ═══════════════════════════════════════════════════════════════════════
# 四、build_speech
# ═══════════════════════════════════════════════════════════════════════
print("\n── 15. build_speech ──")
r = resolve_matches(EVENTS_MANY, "", "delete", TODAY, date_str="2026-05-31")
speech = build_speech(r, "delete")
check("batch_confirm_delete speech 含日期", "明天" in speech)
check("batch_confirm_delete speech 含计数", "3" in speech)

r = resolve_matches(EVENTS_ONE, "", "delete", TODAY, date_str="2026-05-31")
speech = build_speech(r, "delete")
check("confirm_delete speech 含时间", "9点" in speech)

r = resolve_matches(EVENTS_EMPTY, "", "delete", TODAY, date_str="2026-05-31")
speech = build_speech(r, "delete")
check("not_found speech 含'没有找到'", "没有找到" in speech)

# ═══════════════════════════════════════════════════════════════════════
# 五、时间过滤
# ═══════════════════════════════════════════════════════════════════════
print("\n── 16. 时间过滤：有时间 + 有标题 → 时间窗口缩小范围 ──")
EVENTS_TIME_SPREAD = [
    {"id": 1, "title": "任务A", "event_date": "2026-05-31", "event_time": "09:00"},
    {"id": 2, "title": "任务B", "event_date": "2026-05-31", "event_time": "09:15"},
    {"id": 3, "title": "任务C", "event_date": "2026-05-31", "event_time": "12:00"},
    {"id": 4, "title": "会议",   "event_date": "2026-05-31", "event_time": "10:00"},
]
r = resolve_matches(EVENTS_TIME_SPREAD, "任务", "delete", TODAY,
                    date_str="2026-05-31", time_str="09:00")
# 09:00 ± 30min = [08:30, 09:30] → 应匹配 id=1 (09:00) 和 id=2 (09:15)，不匹配 id=3 (12:00)
check("时间过滤后只含2条", len(r["candidates"]) == 2)
check("包含 任务A", any(c["id"] == 1 for c in r["candidates"]))
check("包含 任务B", any(c["id"] == 2 for c in r["candidates"]))

print("── 17. 时间过滤：有时间 + 无标题 → 纯时间窗口 ──")
r = resolve_matches(EVENTS_TIME_SPREAD, "", "delete", TODAY,
                    date_str="2026-05-31", time_str="12:00")
# 12:00 ± 30min = [11:30, 12:30] → 应只匹配 id=3
check("只有时间 → 确认删除", r["action"] == "confirm_delete")
check("匹配到 任务C", r["event"]["id"] == 3)

print("── 18. 时间过滤：无时间 + 有标题 → 全量匹配（不变）──")
r = resolve_matches(EVENTS_TIME_SPREAD, "任务", "delete", TODAY,
                    date_str="2026-05-31")
# 没有时间过滤 → 所有"任务"都匹配（id=1,2,3）
check("无时间 → 3条匹配", len(r["candidates"]) == 3)

print("── 19. 时间过滤：时间窗口 ±30 分钟边界 ──")
r = resolve_matches(EVENTS_TIME_SPREAD, "", "delete", TODAY,
                    date_str="2026-05-31", time_str="09:30")
# 09:30 ± 30min → 应匹配 09:00, 09:15（不匹配 10:00，刚好30min差）
check("09:30匹配09:15", any(c["event_time"] == "09:15" for c in r.get("candidates", [])))

print("── 20. 时间过滤：时间窗口外无匹配 → 回退全量 ──")
r = resolve_matches(EVENTS_TIME_SPREAD, "会议", "delete", TODAY,
                    date_str="2026-05-31", time_str="09:00")
# "会议"在时间窗口 09:00±30min 内没有，但全量中有 id=4 at 10:00
# 回退逻辑：有标题 + 时间过滤无匹配 → 全量标题匹配
check("回退全量后找到会议", r["action"] == "confirm_delete")
check("匹配到 会议 id=4", r["event"]["id"] == 4)

print("── 21. 时间过滤：format 异常不崩溃 ──")
r = resolve_matches(EVENTS_TIME_SPREAD, "", "delete", TODAY,
                    date_str="2026-05-31", time_str="abc")
check("异常时间字符串不崩溃", r["action"] in ("confirm_delete", "batch_confirm_delete"))

# ═══════════════════════════════════════════════════════════════════════
# 汇总
# ═══════════════════════════════════════════════════════════════════════
print(f"\n{'='*50}")
print(f"通过: {_p}  失败: {_f}  总计: {_p+_f}")
if _f:
    print("⚠️  有测试失败，请检查！")
    sys.exit(1)
else:
    print("ALL PASS")

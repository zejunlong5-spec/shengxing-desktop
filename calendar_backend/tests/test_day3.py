"""
Day3 逻辑测试 —— 不依赖 pytest / dateparser / whisper / LLM，可直接 `python3 test_day3.py` 运行。
重型依赖（时间解析 / 取库 / 播报）全部用假实现注入，专测意图、匹配、冲突、提醒、编排逻辑。
"""
import sys, os
from datetime import datetime

# 指向后端根目录（本文件位于 <backend>/tests/）
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import intent
import conflict
import reminder
import voice_command as vc

# ---- 迷你断言框架 ----
_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond:
        _p += 1; print(f"  OK {name}")
    else:
        _f += 1; print(f"  FAIL {name}")

# ---- 固定的假依赖 ----
TODAY = datetime(2026, 5, 29)
FAKE_DB = {
    "2026-05-30": [
        {"id": 42, "title": "开会",   "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},
        {"id": 43, "title": "看医生", "event_date": "2026-05-30", "event_time": "15:00", "reminder": 1, "reminded": 0},
    ],
    "2026-05-31": [
        {"id": 50, "title": "羽毛球", "event_date": "2026-05-31", "event_time": "19:00", "reminder": 1, "reminded": 0},
    ],
}
def fake_fetch(date):
    return list(FAKE_DB.get(date, []))

def fake_parse(text):
    d = t = None
    if "大后天" in text: d = "2026-06-01"
    elif "后天" in text: d = "2026-05-31"
    elif "明天" in text: d = "2026-05-30"
    elif "今天" in text: d = "2026-05-29"
    if "三点" in text or "下午" in text: t = "15:00"
    elif "九点" in text or "上午" in text or "早上" in text: t = "09:00"
    elif "晚上" in text: t = "19:00"
    return (d, t, "fake")

_spoken = []
def fake_speak(text):
    _spoken.append(text)


print("\n[intent] intent detect")
check("add", intent.detect_intent("提醒我明天开会") == "add")
check("query", intent.detect_intent("明天有什么事") == "query")
check("delete", intent.detect_intent("取消明天的会") == "delete")
check("update", intent.detect_intent("把明天开会改到后天") == "update")
check("update over delete", intent.detect_intent("取消的会改到后天") == "update")

print("\n[intent] title extract")
check("extract title 1", intent.extract_title("提醒我明天下午三点开会", "add") == "开会")
check("extract title 2", intent.extract_title("取消明天的看医生", "delete") == "看医生")
check("extract title 3", intent.extract_title("把明天的开会", "update") == "开会")

print("\n[intent] split / relative")
b, a, kw = intent.split_update("把明天的开会改到后天下午三点")
check("split before", b == "把明天的开会")
check("split after", a == "后天下午三点")
check("split keyword", kw == "改到")
check("no kw->after empty", intent.split_update("明天的会")[2] is None)
check("delta 1h=60", intent.parse_relative_delta("推迟一小时") == 60)
check("delta 30m=30", intent.parse_relative_delta("提前30分钟") == 30)
check("delta 1.5h=90", intent.parse_relative_delta("一个半小时") == 90)
check("delta 1d=1440", intent.parse_relative_delta("顺延一天") == 1440)

print("\n[intent] fuzzy match")
evs = FAKE_DB["2026-05-30"]
check("match 1", len(intent.match_events(evs, "看医生")) == 1)
check("empty title->all", len(intent.match_events(evs, "")) == 2)
check("no match", len(intent.match_events(evs, "买菜做饭")) == 0)

print("\n[conflict] check")
c1 = conflict.check_conflict("2026-05-30", "09:15", fetch=fake_fetch, window_minutes=30)
check("09:15 vs 09:00", len(c1) == 1 and c1[0]["id"] == 42)
c2 = conflict.check_conflict("2026-05-30", "09:15", exclude_id=42, fetch=fake_fetch, window_minutes=30)
check("exclude self", len(c2) == 0)
c3 = conflict.check_conflict("2026-05-30", "12:00", fetch=fake_fetch, window_minutes=30)
check("no conflict", len(c3) == 0)

print("\n[reminder] select_due")
now = datetime(2026, 5, 30, 9, 0, 10)
rows = [
    {"id": 1, "title": "now",  "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},
    {"id": 2, "title": "future","event_date": "2026-05-30", "event_time": "15:00", "reminder": 1, "reminded": 0},
    {"id": 3, "title": "stale", "event_date": "2026-05-29", "event_time": "09:00", "reminder": 1, "reminded": 0},
    {"id": 4, "title": "done",  "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 1},
    {"id": 5, "title": "off",   "event_date": "2026-05-30", "event_time": "09:00", "reminder": 0, "reminded": 0},
]
notify, silence = reminder.select_due(rows, now)
check("1 notify", len(notify) == 1 and notify[0]["id"] == 1)
check("1 silence", len(silence) == 1 and silence[0]["id"] == 3)

print("\n[voice_command] add")
r = vc.handle_command("提醒我后天下午三点开会", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("add action", r["action"] == "prefill_create")
check("add date", r["date"] == "2026-05-31")
check("add time", r["time"] == "15:00")
check("add title", r["title"] == "开会")

print("\n[voice_command] query")
_spoken.clear()
r = vc.handle_command("明天有什么事", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("query action", r["action"] == "show_date")
check("query 2 events", len(r["events"]) == 2)
check("query spoken", len(_spoken) == 1 and "明天有 2 个事件" in _spoken[0])

print("\n[voice_command] delete")
r = vc.handle_command("取消明天的看医生", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("del confirm", r["action"] == "confirm_delete")
check("del id=43", r["event"]["id"] == 43)
r = vc.handle_command("取消明天的安排", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("del batch_confirm", r["action"] == "batch_confirm_delete" and len(r["candidates"]) == 2)
r = vc.handle_command("取消明天的健身", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("del not_found", r["action"] == "not_found")

print("\n[voice_command] update")
r = vc.handle_command("把明天的开会改到后天", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("upd confirm", r["action"] == "confirm_update")
check("upd new_date", r["new_date"] == "2026-05-31")
check("upd keep time", r["new_time"] == "09:00")
r = vc.handle_command("把明天的看医生推迟一小时", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("upd relative", r["action"] == "confirm_update")
check("upd 15+1=16", r["new_time"] == "16:00" and r["new_date"] == "2026-05-30")

print("\n" + "=" * 40)
print(f"Result: {_p} passed, {_f} failed")
sys.exit(1 if _f else 0)

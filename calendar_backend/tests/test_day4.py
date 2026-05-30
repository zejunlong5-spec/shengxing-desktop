# tests/test_day4.py —— 在 calendar_backend/tests/ 下；从 agenda 子包导入被测纯函数。
import sys, os
# 把 calendar_backend/（tests 的上一级）加进 sys.path，便于 import agenda.* 与 crud
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond: _p += 1; print(f"  PASS {name}")
    else:    _f += 1; print(f"  FAIL {name}")

from agenda.analytics import analyze_range
from agenda.travel import detect_trips, build_booking_plan, leftticket_url
from agenda.briefing import _fallback, _has_tight

EV = [
    {"id": 1, "title": "周会",          "event_date": "2026-06-01", "event_time": "10:00", "category": "工作", "reminder": 1, "description": ""},
    {"id": 2, "title": "客户电话",      "event_date": "2026-06-01", "event_time": "10:20", "category": "工作", "reminder": 1, "description": ""},
    {"id": 3, "title": "去上海参加发布会", "event_date": "2026-06-03", "event_time": "14:00", "category": "出差", "reminder": 1, "description": "上海"},
    {"id": 4, "title": "上海客户拜访",   "event_date": "2026-06-04", "event_time": "09:30", "category": "出差", "reminder": 0, "description": ""},
]

print("[analytics] 数据分析")
a = analyze_range(EV, "2026-06-01", "2026-06-07")
check("总数=4", a["total_events"] == 4)
check("有事件的天=3", a["days_with_events"] == 3)
check("最忙=06-01(2)", a["busiest_day"]["date"] == "2026-06-01" and a["busiest_day"]["count"] == 2)
check("紧凑对=1 且间隔20", len(a["tight_pairs"]) == 1 and a["tight_pairs"][0]["gap_minutes"] == 20)
check("分类统计 工作2/出差2", a["by_category"].get("工作") == 2 and a["by_category"].get("出差") == 2)
check("开提醒=3", a["reminders_on"] == 3)
check("06-01 首/末时间", a["by_day"][0]["first"] == "10:00" and a["by_day"][0]["last"] == "10:20")
empty = analyze_range([], "2026-06-01", "2026-06-07")
check("空数据不报错且全0", empty["total_events"] == 0 and empty["busiest_day"] is None)

print("\n[travel] 出行探测")
trips = detect_trips(EV, "北京")
check("识别到上海行程", "上海" in trips and len(trips["上海"]) == 2)
check("home=上海时不识别上海", "上海" not in detect_trips(EV, "上海"))
check("纯本地事件无行程", detect_trips(EV[:2], "北京") == {})

print("\n[travel] 订票计划")
plan = build_booking_plan(EV, "北京")
check("仅一条行程", len(plan["trips"]) == 1)
t = plan["trips"][0]
check("目的=上海", t["destination"] == "上海")
check("去程：13:00 前到（14:00-60min）", t["outbound"]["arrive_by"].endswith("13:00"))
check("去程日期=06-03", t["outbound"]["suggest_depart_date"] == "2026-06-03")
check("去程站 北京南→上海虹桥", t["outbound"]["from_station"] == "北京南" and t["outbound"]["to_station"] == "上海虹桥")
check("返程：10:30 后走（09:30+60min）", t["return"]["depart_after"].endswith("10:30"))
check("返程日期=06-04", t["return"]["suggest_depart_date"] == "2026-06-04")
check("deeplink 携带日期", "date=2026-06-03" in t["outbound"]["deeplink"])
check("含免责声明", "不代订票" in plan["disclaimer"])
check("默认不填候选车次", t["outbound"]["candidate_trains"] == [])
check("未知城市退回首页", leftticket_url("某地", "", "另地", "", "2026-06-03") == "https://www.12306.cn/")
no_trip = build_booking_plan(EV[:2], "北京")
check("无出行→空计划", no_trip["trips"] == [])

print("\n[briefing] 简报兜底")
bd = [
    {"date": "2026-06-01", "weekday": "星期一", "items": [
        {"time": "10:00", "title": "周会", "category": "工作"},
        {"time": "10:20", "title": "客户电话", "category": "工作"}]},
    {"date": "2026-06-02", "weekday": "星期二", "items": []},
]
fb = _fallback(bd)
check("两天简报", len(fb) == 2)
check("空天文案含'没有安排'", "没有安排" in fb[1]["summary"])
check("有事天含数量", "共 2 个安排" in fb[0]["summary"])
check("紧凑→tips 非空", len(fb[0]["tips"]) == 1)
check("_has_tight=True", _has_tight(bd[0]["items"]) is True)
check("_has_tight 单件=False", _has_tight([{"time": "10:00", "title": "x"}]) is False)

print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
sys.exit(1 if _f else 0)

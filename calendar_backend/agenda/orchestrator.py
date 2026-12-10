"""
行程分析编排器（Day4）。

把"取数 → 三段（数据分析 / 每日简报 / 12306 订票计划） → 装配"收在一处，
端点只管把请求参数透传进来。范围/家乡城市/分段都可缺省。

导入说明：本模块在 agenda 子包内，引用同包模块用 from agenda.xxx；引用根级 crud 直接 import。
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from crud import get_events_by_range
from agenda.analytics import analyze_range
from agenda.briefing import generate_briefing
from agenda.travel import build_booking_plan

_WEEKDAY = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

DEFAULT_DAYS = 7
DEFAULT_HOME_CITY = "北京"          # 无设置时的兜底；前端会带上 store.homeCity
ALL_SECTIONS = ("analysis", "briefing", "booking")


def _default_range():
    today = datetime.now().date()
    return (today.strftime("%Y-%m-%d"),
            (today + timedelta(days=DEFAULT_DAYS - 1)).strftime("%Y-%m-%d"))


def _group_by_day(events: List[Dict[str, Any]], start: str, end: str) -> List[Dict[str, Any]]:
    """生成连续日期桶（含空天），便于简报写"今天没安排"。"""
    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    buckets: Dict[str, Dict[str, Any]] = {}
    cur = s
    while cur <= e:
        ds = cur.strftime("%Y-%m-%d")
        buckets[ds] = {"date": ds, "weekday": _WEEKDAY[cur.weekday()], "items": []}
        cur += timedelta(days=1)
    for ev in sorted(events, key=lambda x: (x["event_date"], x["event_time"])):
        if ev["event_date"] in buckets:
            buckets[ev["event_date"]]["items"].append({
                "time": ev["event_time"], "title": ev["title"],
                "category": ev.get("category", "default"),
            })
    return [buckets[k] for k in sorted(buckets)]


def _normalize_event(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """把前端 IndexedDB 事件归一化成统计/简报/出行规划期望的结构。

    容错：缺日期/时间的脏数据直接丢弃（否则会让 min()/strptime 崩掉整份报告）；
    reminder 统一成 0/1（SQLite 是整数，IndexedDB 是布尔，两者都能被 truthy 判断）；
    id 原样保留（可能是 UUID 字符串，仅用于排查，不参与计算）。
    """
    if not isinstance(raw, dict):
        return None
    d = str(raw.get("event_date") or "").strip()
    t = str(raw.get("event_time") or "").strip()
    if not d or not t:
        return None
    # 兼容 "2026-12-11T10:00:00.000Z" / "10:00:00" 这类格式
    if len(t) >= 5 and t[2] == ":":
        t = t[:5]
    try:
        datetime.strptime(d, "%Y-%m-%d")
        datetime.strptime(t, "%H:%M")
    except ValueError:
        return None
    return {
        "id": raw.get("id"),
        "title": str(raw.get("title") or "").strip() or "未命名日程",
        "description": str(raw.get("description") or ""),
        "event_date": d,
        "event_time": t,
        "category": raw.get("category") or "default",
        "reminder": 1 if raw.get("reminder", 1) else 0,
    }


def _events_from_payload(events: List[Dict[str, Any]],
                         start: str, end: str) -> List[Dict[str, Any]]:
    """使用前端上传的事件（日历同源），过滤到闭区间并按日期/时间排序。"""
    out: List[Dict[str, Any]] = []
    for raw in events:
        ev = _normalize_event(raw)
        if ev and start <= ev["event_date"] <= end:
            out.append(ev)
    return sorted(out, key=lambda x: (x["event_date"], x["event_time"]))


def build_agenda_report(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    home_city: Optional[str] = None,
    sections: Optional[List[str]] = None,
    events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    d_start, d_end = _default_range()
    start_date = start_date or d_start
    end_date = end_date or d_end
    home_city = (home_city or DEFAULT_HOME_CITY).strip()
    want = set(sections) if sections else set(ALL_SECTIONS)

    # events is not None（含空列表）→ 以前端日历数据为准；
    # 为 None 时才回退查 SQLite，兼容老客户端与内部直接调用。
    if events is not None:
        events = _events_from_payload(events, start_date, end_date)
    else:
        events = get_events_by_range(start_date, end_date)

    report: Dict[str, Any] = {
        "scope": {"start_date": start_date, "end_date": end_date},
        "home_city": home_city,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if "analysis" in want:
        report["data_analysis"] = analyze_range(events, start_date, end_date)
    if "briefing" in want:
        report["daily_briefing"] = generate_briefing(_group_by_day(events, start_date, end_date))
    if "booking" in want:
        report["booking_plan"] = build_booking_plan(events, home_city)
    return report

"""
日程统计（Day4，纯函数，可脱离 DB/LLM 单测）。

输入是 crud 取出的事件 dict 列表；输出是 schemas.DataAnalysis 对应的结构。
事件无时长字段（沿用 Day3 结论），所以统计以"数量 / 起点间隔"为主，不臆造时长。
"""

from datetime import datetime
from collections import Counter, defaultdict
from typing import List, Dict, Any

_DT = "%Y-%m-%d %H:%M"


def _to_dt(e: Dict[str, Any]) -> datetime:
    return datetime.strptime(f"{e['event_date']} {e['event_time']}", _DT)


def analyze_range(
    events: List[Dict[str, Any]],
    start_date: str,
    end_date: str,
    tight_minutes: int = 30,
) -> Dict[str, Any]:
    total = len(events)

    by_cat = Counter((e.get("category") or "default") for e in events)

    by_day_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in events:
        by_day_map[e["event_date"]].append(e)

    by_day = [
        {
            "date": d,
            "count": len(v),
            "first": min(x["event_time"] for x in v),
            "last": max(x["event_time"] for x in v),
        }
        for d, v in sorted(by_day_map.items())
    ]

    busiest = max(by_day, key=lambda x: x["count"], default=None)

    # 紧凑对：同日相邻两件，起点间隔 0 ≤ gap < tight_minutes
    tight: List[Dict[str, Any]] = []
    for d, v in by_day_map.items():
        s = sorted(v, key=lambda x: x["event_time"])
        for a, b in zip(s, s[1:]):
            try:
                gap = (_to_dt(b) - _to_dt(a)).total_seconds() / 60
            except (ValueError, KeyError):
                continue
            if 0 <= gap < tight_minutes:
                tight.append({
                    "date": d,
                    "a": a["title"], "a_time": a["event_time"],
                    "b": b["title"], "b_time": b["event_time"],
                    "gap_minutes": int(gap),
                })

    reminders_on = sum(1 for e in events if e.get("reminder", 1))

    return {
        "range": {"start_date": start_date, "end_date": end_date},
        "total_events": total,
        "days_with_events": len(by_day_map),
        "busiest_day": ({"date": busiest["date"], "count": busiest["count"]} if busiest else None),
        "by_category": dict(by_cat),
        "by_day": by_day,
        "tight_pairs": tight,
        "reminders_on": reminders_on,
    }

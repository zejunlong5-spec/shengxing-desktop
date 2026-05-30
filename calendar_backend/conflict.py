"""
防冲突检测（Day3）。

设计决策：
- 事件无时长字段，"冲突"= 同日内另一事件与目标时间相差 < window_minutes。
- fetch 可注入：默认用 crud.get_events_by_date，单测时塞假数据，不依赖真库。
- 修改场景用 exclude_id 排除事件自身（否则永远和自己冲突）。
"""

from datetime import datetime
from typing import List, Dict, Any, Optional, Callable

_FMT = "%Y-%m-%d %H:%M"


def _to_dt(date_str: str, time_str: str) -> datetime:
    return datetime.strptime(f"{date_str} {time_str}", _FMT)


def check_conflict(
    date_str: str,
    time_str: str,
    *,
    exclude_id: Optional[int] = None,
    window_minutes: int = 30,
    fetch: Optional[Callable[[str], List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """
    返回与 (date_str, time_str) 在 ±window_minutes 内冲突的事件列表（可能为空）。

    参数：
        exclude_id     : 修改场景下排除事件自身
        window_minutes : 冲突判定窗口，默认前后 30 分钟
        fetch          : 取某日事件的函数；默认用 crud.get_events_by_date，
                         测试时可注入假数据，无需真库。
    """
    if fetch is None:
        from crud import get_events_by_date as fetch   # 延迟导入，避免测试强依赖

    try:
        target = _to_dt(date_str, time_str)
    except (ValueError, TypeError):
        return []   # 时间非法不判冲突，交给上游 Pydantic 校验

    conflicts: List[Dict[str, Any]] = []
    for ev in fetch(date_str):
        if exclude_id is not None and ev.get("id") == exclude_id:
            continue
        try:
            other = _to_dt(ev["event_date"], ev["event_time"])
        except (ValueError, KeyError, TypeError):
            continue
        if abs((target - other).total_seconds()) < window_minutes * 60:
            conflicts.append(ev)
    return conflicts


def describe_conflicts(conflicts: List[Dict[str, Any]]) -> str:
    """生成一句可展示/可播报的冲突说明。"""
    if not conflicts:
        return ""
    parts = [f"{c['event_time']} {c['title']}" for c in conflicts]
    return "该时段已有安排：" + "，".join(parts)

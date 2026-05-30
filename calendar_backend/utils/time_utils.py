"""
时间计算工具类 —— 时间转换、窗口过滤、新时间推算、时间邻近度评分。

汇集 conflict.py 的 _to_dt、match_resolver.py 的 _filter_by_time/compute_new_time、
以及 intent.py 的 _time_proximity_score。
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

_FMT = "%Y-%m-%d %H:%M"


class TimeCalculator:
    """时间计算工具类（纯函数，无状态）。"""

    @staticmethod
    def to_datetime(date_str: str, time_str: str) -> datetime:
        """'2026-05-30' + '14:00' → datetime(2026, 5, 30, 14, 0)"""
        return datetime.strptime(f"{date_str} {time_str}", _FMT)

    @staticmethod
    def filter_by_window(
        events: List[Dict[str, Any]],
        time_str: Optional[str],
        window_minutes: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        按时间窗口过滤事件，返回在 time_str ± window_minutes 范围内的事件。

        用于 delete/update 场景：用户说了具体时间（如"九点"），先用时间缩小候选范围。
        窗口设为 ±30 分钟以容忍语音识别的轻微偏差和事件时间的常见偏移。
        """
        if not time_str:
            return events
        try:
            target_h, target_m = map(int, time_str.split(":"))
            target_minutes = target_h * 60 + target_m
        except (ValueError, AttributeError):
            return events

        filtered = []
        for ev in events:
            ev_time = ev.get("event_time", "")
            try:
                eh, em = map(int, ev_time.split(":"))
                ev_minutes = eh * 60 + em
            except (ValueError, AttributeError):
                filtered.append(ev)  # 时间格式异常的事件保留，不丢弃
                continue
            if abs(ev_minutes - target_minutes) <= window_minutes:
                filtered.append(ev)
        return filtered

    @staticmethod
    def compute_new_time(
        target:        Dict[str, Any],
        new_date:      Optional[str],
        new_time:      Optional[str],
        keyword:       Optional[str],
        delta_minutes: Optional[int],
    ) -> Dict[str, Optional[str]]:
        """
        根据"绝对新时间"或"推迟/提前相对量"计算目标事件的新日期时间。

        - 相对模式（推迟/提前/顺延）：在原时间上叠加 delta_minutes
        - 绝对模式：直接用新值；只说了日期没说时间则沿用原事件时间
        """
        relative = keyword in ("推迟", "延期", "顺延", "提前")
        if relative and delta_minutes is not None:
            sign = -1 if keyword == "提前" else 1
            try:
                base = datetime.strptime(
                    f"{target['event_date']} {target['event_time']}", _FMT
                )
            except (ValueError, KeyError):
                return {"event_date": new_date, "event_time": new_time}
            nt = base + timedelta(minutes=sign * delta_minutes)
            return {
                "event_date": nt.strftime("%Y-%m-%d"),
                "event_time": nt.strftime("%H:%M"),
            }
        # 绝对：缺哪边沿用原值
        return {
            "event_date": new_date or target.get("event_date"),
            "event_time": new_time or target.get("event_time"),
        }

    @staticmethod
    def proximity_score(
        event_time: Optional[str],
        query_time: Optional[str],
    ) -> float:
        """
        计算时间邻近度（0~1）。

        - diff = 0 分钟 → 1.0（精确匹配）
        - 每 30 分钟衰减 ~0.17，3 小时（180 分钟）后衰减到 0
        - query_time 为 None → 返回 0（不影响纯标题匹配）

        公式：max(0, 1.0 - diff_min / 180)
        """
        if not query_time or not event_time:
            return 0.0
        try:
            eh, em = map(int, event_time.split(":"))
            qh, qm = map(int, query_time.split(":"))
            diff_min = abs((eh * 60 + em) - (qh * 60 + qm))
            return max(0.0, 1.0 - diff_min / 180.0)
        except (ValueError, TypeError):
            return 0.0

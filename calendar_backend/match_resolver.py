"""
匹配解析器 —— "意图识别后 → 找到候选事件 → 生成确认动作" 共享逻辑。

解决 voice_command.py 和 routes/voice.py 中 delete/update 分支代码重复问题：
  - 两个模块各自实现了相同的 "fetch → fuzzy_match → branch(0/1/many)" 流程
  - 本模块提取为纯函数 resolve_matches()，两端共用，消除冗余

新增 batch_confirm_delete / batch_confirm_update 动作类型：
  - 当用户只给时间不给标题（如"取消明天的"），匹配到多条事件时
  - 前端以逐个弹窗方式让用户确认每个事件，而非静态 toast 列表

依赖：仅依赖 intent.py（标准库），可脱离数据库/LLM 单测。
"""

from datetime import datetime
from typing import Optional, Dict, Any, List

from utils.match_utils import FuzzyEventMatcher
from utils.time_utils import TimeCalculator
from utils.text_utils import DateTimeHumanizer

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────────────────────
# 核心：resolve_matches
# ────────────────────────────────────────────────────────────────────────────
def resolve_matches(
    events: List[Dict[str, Any]],
    title: str,
    intent: str,
    today: datetime,
    *,
    date_str: Optional[str] = None,
    time_str: Optional[str] = None,
    # update 专用参数
    new_date: Optional[str] = None,
    new_time: Optional[str] = None,
    new_title: Optional[str] = None,
    delta_minutes: Optional[int] = None,
    update_kw: Optional[str] = None,
) -> Dict[str, Any]:
    """
    在候选事件列表中按标题模糊匹配，返回统一的结构化动作。

    参数：
        events    : 候选事件列表（通常是某天的所有事件，按时间排序）
        title     : 从语音中抽取的事件标题关键词，可为空字符串
        intent    : "delete" | "update"
        today     : 基准日期（用于生成文案）
        date_str  : 关联日期（用于 speech/reporting）
        time_str  : 从语音中解析的时间（"HH:MM"），用于缩小候选范围
        new_date / new_time / new_title : 仅 update 时使用
        delta_minutes : 相对时间偏移量
        update_kw     : 修改关键词（"改到"/"推迟"/"提前"等）

    返回：
        {
          "action": "confirm_delete" | "batch_confirm_delete" |
                    "disambiguate_delete" | "not_found" |
                    "confirm_update" | "batch_confirm_update" |
                    "disambiguate_update",
          "candidates": [...],           # 多条时存在
          "event": {...},                # 单条时存在 (delete)
          "new_date": "...",             # update 时存在
          "new_time": "...",             # update 时存在
          "speech_fields": {...},        # 供调用方拼接播报文案的素材
        }

    匹配策略（标题优先，时间其次）：
        - 先按时间窗口过滤（如有 time_str）
        - 再按标题模糊匹配
        - 标题优先级高于时间
    """
    title = (title or "").strip()
    original_events = events  # 保存原始列表，用于回退

    # ── 时间窗口过滤（标题优先，时间辅助缩小范围）─────────────────────
    if time_str:
        events = TimeCalculator.filter_by_window(events, time_str)

    matches = FuzzyEventMatcher.match(events, title)       # [(event, score), ...]
    title_empty = not title

    is_update = intent == "update"

    # ── 无匹配 + 有时间过滤 → 回退到全量匹配（不过滤时间）────────────
    if not matches and time_str and title:
        # 时间窗口内无匹配，但用户提供了标题关键词
        # 回退：不过滤时间，全量标题匹配（标题优先原则）
        matches = FuzzyEventMatcher.match(original_events, title)
        if matches:
            logger.info(
                f"时间窗口过滤无匹配，回退全量: time={time_str} title={title!r}"
            )

    # ── 无匹配 ──────────────────────────────────────────────────────────
    if not matches:
        kw_display = f"「{title}」" if title else "相关"
        day_label = DateTimeHumanizer.date(date_str, today) if date_str else ""
        return {
            "action": "not_found",
            "date":   date_str,
            "title":  title,
            "speech_fields": {
                "day_label":  day_label,
                "kw_display": kw_display,
            },
        }

    # ── 判定 action ─────────────────────────────────────────────────────
    if len(matches) == 1:
        # 单条匹配
        action = f"confirm_{intent}"
        ev = matches[0][0]
        result: Dict[str, Any] = {
            "action": action,
            "date":   date_str or ev.get("event_date"),
            "event":  ev,
            "speech_fields": {
                "day_label":  DateTimeHumanizer.date(date_str or ev.get("event_date", ""), today),
                "time_label": DateTimeHumanizer.time(ev.get("event_time")),
                "title":      ev.get("title", ""),
            },
        }
    else:
        # 多条匹配
        candidates = [ev for ev, _ in matches]
        if title_empty:
            action = f"batch_confirm_{intent}"
        else:
            action = f"disambiguate_{intent}"

        result = {
            "action":     action,
            "date":       date_str,
            "candidates": candidates,
            "speech_fields": {
                "day_label": DateTimeHumanizer.date(date_str, today) if date_str else "",
                "count":     len(candidates),
            },
        }

    # ── update 专用：为每个候选/事件生成修改提案 ─────────────────────
    if is_update:
        if "event" in result:
            ev = result["event"]
            nt = TimeCalculator.compute_new_time(ev, new_date, new_time, update_kw, delta_minutes)
            result["new_date"] = nt["event_date"]
            result["new_time"] = nt["event_time"]
            result["speech_fields"]["new_day_label"] = (
                DateTimeHumanizer.date(nt["event_date"], today) if nt["event_date"] else ""
            )
            result["speech_fields"]["new_time_label"] = DateTimeHumanizer.time(nt["event_time"])
        elif "candidates" in result:
            def _make_proposal(ev: Dict[str, Any]) -> Dict[str, Any]:
                nt = TimeCalculator.compute_new_time(ev, new_date, new_time, update_kw, delta_minutes)
                return {**ev, "new_date": nt["event_date"], "new_time": nt["event_time"]}
            result["candidates"] = [_make_proposal(ev) for ev in result["candidates"]]

    return result

# ── 向后兼容别名（build_speech 已提取到 utils/speech_utils.py）──────────
from utils.speech_utils import build_speech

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

from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from intent import match_events

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

_FMT = "%Y-%m-%d %H:%M"


# ────────────────────────────────────────────────────────────────────────────
# 文案美化（播报 / toast 用）—— 从 voice_command.py 导入以避免循环依赖，
# 但为独立可测，在此也提供一份本地实现供本模块内部使用
# ────────────────────────────────────────────────────────────────────────────
def _humanize_time(time_str: Optional[str]) -> str:
    """'15:30' -> '下午3点30分'"""
    if not time_str:
        return ""
    try:
        h, m = map(int, time_str.split(":"))
    except ValueError:
        return time_str
    if h < 6:
        period, disp = "凌晨", h or 12
    elif h < 12:
        period, disp = "上午", h
    elif h == 12:
        period, disp = "中午", 12
    elif h < 18:
        period, disp = "下午", h - 12
    else:
        period, disp = "晚上", h - 12
    suffix = f"{m}分" if m else ""
    return f"{period}{disp}点{suffix}"


def _humanize_date(date_str: str, today: Optional[datetime] = None) -> str:
    """'2026-05-31' -> '明天'，超出相对范围则返回 '5月31日'"""
    today = (today or datetime.now()).date()
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return date_str
    diff = (d - today).days
    label = {0: "今天", 1: "明天", 2: "后天", -1: "昨天"}.get(diff)
    return label or f"{d.month}月{d.day}日"


# ────────────────────────────────────────────────────────────────────────────
# 修改时间计算（绝对 / 相对）
# ────────────────────────────────────────────────────────────────────────────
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


# ────────────────────────────────────────────────────────────────────────────
# 时间窗口过滤
# ────────────────────────────────────────────────────────────────────────────
def _filter_by_time(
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
        events = _filter_by_time(events, time_str)

    matches = match_events(events, title)       # [(event, score), ...]
    title_empty = not title

    is_update = intent == "update"

    # ── 无匹配 + 有时间过滤 → 回退到全量匹配（不过滤时间）────────────
    if not matches and time_str and title:
        # 时间窗口内无匹配，但用户提供了标题关键词
        # 回退：不过滤时间，全量标题匹配（标题优先原则）
        matches = match_events(original_events, title)
        if matches:
            logger.info(
                f"时间窗口过滤无匹配，回退全量: time={time_str} title={title!r}"
            )

    # ── 无匹配 ──────────────────────────────────────────────────────────
    if not matches:
        kw_display = f"「{title}」" if title else "相关"
        day_label = _humanize_date(date_str, today) if date_str else ""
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
                "day_label":  _humanize_date(date_str or ev.get("event_date", ""), today),
                "time_label": _humanize_time(ev.get("event_time")),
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
                "day_label": _humanize_date(date_str, today) if date_str else "",
                "count":     len(candidates),
            },
        }

    # ── update 专用：为每个候选/事件生成修改提案 ─────────────────────
    if is_update:
        if "event" in result:
            ev = result["event"]
            nt = compute_new_time(ev, new_date, new_time, update_kw, delta_minutes)
            result["new_date"] = nt["event_date"]
            result["new_time"] = nt["event_time"]
            result["speech_fields"]["new_day_label"] = (
                _humanize_date(nt["event_date"], today) if nt["event_date"] else ""
            )
            result["speech_fields"]["new_time_label"] = _humanize_time(nt["event_time"])
        elif "candidates" in result:
            def _make_proposal(ev: Dict[str, Any]) -> Dict[str, Any]:
                nt = compute_new_time(ev, new_date, new_time, update_kw, delta_minutes)
                return {**ev, "new_date": nt["event_date"], "new_time": nt["event_time"]}
            result["candidates"] = [_make_proposal(ev) for ev in result["candidates"]]

    return result


# ────────────────────────────────────────────────────────────────────────────
# 播报文案构建（供调用方使用，避免硬编码字符串分散在各处）
# ────────────────────────────────────────────────────────────────────────────
def build_speech(result: Dict[str, Any], intent: str) -> str:
    """
    根据 resolve_matches() 返回的结构生成播报/toast 文案。
    """
    action = result.get("action", "")
    sf = result.get("speech_fields", {})

    # delete 系列
    if action == "not_found":
        day = sf.get("day_label", "")
        kw  = sf.get("kw_display", "相关")
        return f"{day}没有找到{kw}的安排" if day else f"没有找到{kw}的安排"

    if action == "confirm_delete":
        return (
            f"要删除{sf.get('day_label','')}"
            f"{sf.get('time_label','')}的"
            f"{sf.get('title','')}吗？"
        )

    if action == "batch_confirm_delete":
        day = sf.get("day_label", "")
        cnt = sf.get("count", 0)
        return f"{day}共有{cnt}个安排，请逐个确认是否删除" if day else f"共有{cnt}个安排，请逐个确认是否删除"

    if action == "disambiguate_delete":
        cnt = sf.get("count", 0)
        return f"找到 {cnt} 个匹配，请选择要删除哪一个"

    # update 系列
    if action == "confirm_update":
        return (
            f"要把{sf.get('title','')}从"
            f"{sf.get('day_label','')}"
            f"{sf.get('time_label','')}"
            f"改到"
            f"{sf.get('new_day_label','')}"
            f"{sf.get('new_time_label','')}吗？"
        )

    if action == "batch_confirm_update":
        day = sf.get("day_label", "")
        cnt = sf.get("count", 0)
        return f"{day}共有{cnt}个安排，请逐个确认修改" if day else f"共有{cnt}个安排，请逐个确认修改"

    if action == "disambiguate_update":
        cnt = sf.get("count", 0)
        return f"找到 {cnt} 个匹配，请选择要修改哪一个"

    return ""

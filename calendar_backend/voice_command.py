"""
语音指令编排器 —— 删除/修改的模糊匹配审核核心。

解决"目前只能添加"的根本原因：
  - LLM (nlp_parser.py) 能正确识别 delete/update 意图，但无法预知
    数据库里存了哪些事件，无法做事件定位。
  - 本模块负责"意图识别后 → 找到候选事件 → 生成确认动作"这一步，
    用模糊匹配（SequenceMatcher + 子串包含）而非精确 LIKE 查询，
    容忍语音识别的轻微偏差。

使用方式（在 routes/voice.py 里调用）：
    from voice_command import handle_command

    @router.post("/api/voice/command")
    def voice_command(body: VoiceCommandReq):
        result = handle_command(
            text=body.text,
            parse_time=time_parser.parse_time,   # 注入时间解析函数
            fetch=crud.get_events_by_date,        # 注入数据库查询（便于单测）
        )
        return result   # 直接返回给前端

返回值 action 字段含义（前端据此展示不同 UI）：
    prefill_create     → 打开预填创建表单
    show_date          → 展示查询结果
    confirm_delete     → 弹单条事件删除确认框
    disambiguate_delete→ 展示多候选，让用户选择要删哪个
    confirm_update     → 弹修改确认框（含新日期/时间预览）
    disambiguate_update→ 展示多候选，让用户选择要改哪个
    need_time          → 提示用户补充日期信息
    not_found          → 该日期/关键词无匹配事件

依赖（parse_time / fetch / speak）均可注入，脱离重型依赖可直接单测。
"""

from datetime import datetime, timedelta
from typing import Optional, Callable, Dict, Any, List
import re

from intent import (
    detect_intent,
    extract_title,
    split_update,
    parse_relative_delta,
    match_events,
)

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

_FMT = "%Y-%m-%d %H:%M"


# ────────────────────────────────────────────────────────────────────────────
# 文案美化（播报 / toast 用）
# ────────────────────────────────────────────────────────────────────────────
def humanize_time(time_str: Optional[str]) -> str:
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


def humanize_date(date_str: str, today: Optional[datetime] = None) -> str:
    """'2026-05-31' -> '明天'，超出相对范围则返回 '5月31日'"""
    today = (today or datetime.now()).date()
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return date_str
    diff = (d - today).days
    label = {0: "今天", 1: "明天", 2: "后天", -1: "昨天"}.get(diff)
    return label or f"{d.month}月{d.day}日"


def _query_speech(date_str: str, events: List[Dict[str, Any]],
                  today: Optional[datetime] = None) -> str:
    day = humanize_date(date_str, today)
    if not events:
        return f"{day}没有安排"
    head  = f"{day}有 {len(events)} 个事件："
    items = "，".join(
        f"{humanize_time(e['event_time'])} {e['title']}" for e in events
    )
    return head + items


# ────────────────────────────────────────────────────────────────────────────
# 修改时间计算（绝对 / 相对）
# ────────────────────────────────────────────────────────────────────────────
def _compute_new_time(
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
# 默认时间解析（当未注入 parse_time 时的简单 fallback）
# ────────────────────────────────────────────────────────────────────────────
def _default_parse_time(text: str, today: Optional[datetime] = None):
    """
    极简规则时间解析（仅用于 parse_time 未注入时的兜底）。
    建议始终注入 time_parser.parse_time 以获得完整解析能力。
    返回 (date_str, time_str, method)。
    """
    now = today or datetime.now()
    date_str = time_str = None
    method = "rule"

    # 日期
    if "今天" in text or "今日" in text:
        date_str = now.strftime("%Y-%m-%d")
    elif "明天" in text or "明日" in text:
        date_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    elif "后天" in text:
        date_str = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    elif "大后天" in text:
        date_str = (now + timedelta(days=3)).strftime("%Y-%m-%d")
    else:
        # 周X
        wk = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
        m = re.search(r"(?:下周|这周|本周|周|星期)([一二三四五六日天])", text)
        if m:
            target_wd = wk.get(m.group(1), 0)
            delta = (target_wd - now.weekday()) % 7
            if delta == 0 and "下周" in text:
                delta = 7
            date_str = (now + timedelta(days=delta or 7)).strftime("%Y-%m-%d")

    # 时间（简单正则）
    m_t = re.search(
        r"([上下早晚中凌]?[午晨]?)([一两三四五六七八九十\d]+)\s*点([半一两三四五六七八九十\d]*分?)",
        text
    )
    if m_t:
        period  = m_t.group(1)
        h_raw   = m_t.group(2)
        min_raw = m_t.group(3)
        cn_map  = {"一":1,"两":2,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}
        h = int(h_raw) if h_raw.isdigit() else cn_map.get(h_raw, 0)
        if "下午" in period or "晚" in period:
            if h < 12:
                h += 12
        mn = 30 if min_raw == "半" else 0
        if min_raw and min_raw not in ("半", ""):
            try:
                mn = int(re.sub(r"分$", "", min_raw))
            except ValueError:
                mn = 0
        time_str = f"{h:02d}:{mn:02d}"

    return date_str, time_str, method


# ────────────────────────────────────────────────────────────────────────────
# 主入口：handle_command
# ────────────────────────────────────────────────────────────────────────────
def handle_command(
    text:       str,
    *,
    parse_time: Optional[Callable] = None,
    fetch:      Optional[Callable] = None,
    speak:      Optional[Callable] = None,
    today:      Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    将语音识别文本路由为结构化动作，供前端确认后再执行写库操作。

    参数（均可注入，方便单测）：
        parse_time : func(text) -> (date_str, time_str, method)
                     未注入时使用内置简单规则 fallback
        fetch      : func(date_str) -> List[Dict]  取某日事件
                     未注入时从 crud 导入
        speak      : func(text) -> None  播报（可选）
        today      : 基准日期，未注入时用 datetime.now()

    返回值（前端据 action 展示不同 UI）：
    ─────────────────────────────────────────────────────────────────────────
    {
      "intent": "add|query|delete|update",
      "action": "prefill_create|show_date|confirm_delete|
                  disambiguate_delete|confirm_update|
                  disambiguate_update|need_time|not_found",
      "speech": "<可播报/toast 文案>",
      # 各 action 附带字段：
      # prefill_create : title, date, time, method
      # show_date      : date, events
      # confirm_delete : date, event            ← 单条匹配
      # disambiguate_delete : date, candidates  ← 多条匹配
      # confirm_update : event, new_date, new_time
      # disambiguate_update : date, candidates（每条含 new_date/new_time）
      # need_time      : title（部分提取）
      # not_found      : date, title
    }
    """
    # ── 初始化 ──────────────────────────────────────────────────────────────
    if parse_time is None:
        parse_time = _default_parse_time
    if fetch is None:
        from crud import get_events_by_date as fetch
    if speak is None:
        speak = lambda _: None
    if today is None:
        today = datetime.now()

    text = (text or "").strip()
    if not text:
        return {
            "intent": None,
            "action": "not_found",
            "speech": "没有听到您说什么，请再试一次",
        }

    intent = detect_intent(text)
    logger.info(f"voice_command: intent={intent!r}  text={text!r}")

    # ════════════════════════════════════════════════════════════════════════
    # 查询：只读，直接播报
    # ════════════════════════════════════════════════════════════════════════
    if intent == "query":
        date_str, _, _ = parse_time(text)
        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "speech": "请说明要查询哪一天的安排",
            }
        events = fetch(date_str)
        speech = _query_speech(date_str, events, today)
        speak(speech)
        return {
            "intent": intent,
            "action": "show_date",
            "date":   date_str,
            "events": events,
            "speech": speech,
        }

    # ════════════════════════════════════════════════════════════════════════
    # 添加：提取标题+时间，回填创建表单
    # ════════════════════════════════════════════════════════════════════════
    if intent == "add":
        date_str, time_str, method = parse_time(text)
        title = extract_title(text, "add")
        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "没识别到时间，请手动选择日期",
            }
        day_label  = humanize_date(date_str, today)
        time_label = humanize_time(time_str) if time_str else ""
        return {
            "intent": intent,
            "action": "prefill_create",
            "title":  title,
            "date":   date_str,
            "time":   time_str,
            "method": method,
            "speech": f"识别为{day_label}{time_label}{title}，请确认",
        }

    # ════════════════════════════════════════════════════════════════════════
    # 删除：模糊匹配 → 单条确认 / 多条消歧 / 未找到
    # ════════════════════════════════════════════════════════════════════════
    if intent == "delete":
        date_str, time_str, _ = parse_time(text)
        title = extract_title(text, "delete")

        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "请说明要取消哪一天的安排",
            }

        events  = fetch(date_str)
        matches = match_events(events, title, query_time=time_str)     # [(event, score), ...]
        day_label = humanize_date(date_str, today)

        # 未找到
        if not matches:
            kw_display = f"“{title}”" if title else "相关"
            return {
                "intent": intent,
                "action": "not_found",
                "date":   date_str,
                "title":  title,
                "speech": f"{day_label}没有找到{kw_display}的安排",
            }

        # 单条 → 直接弹确认
        if len(matches) == 1:
            ev = matches[0][0]
            return {
                "intent": intent,
                "action": "confirm_delete",
                "date":   date_str,
                "event":  ev,
                "speech": (
                    f"要删除{day_label}{humanize_time(ev['event_time'])}的"
                    f"{ev['title']}吗？"
                ),
            }

        # 多条 → 消歧
        candidates = [ev for ev, _ in matches]
        return {
            "intent":     intent,
            "action":     "disambiguate_delete",
            "date":       date_str,
            "candidates": candidates,
            "speech":     f"找到 {len(candidates)} 个匹配，请选择要删除哪一个",
        }

    # ════════════════════════════════════════════════════════════════════════
    # 修改：split_update → 模糊匹配 → 计算新时间 → 确认 / 消歧
    # ════════════════════════════════════════════════════════════════════════
    if intent == "update":
        before, after, kw = split_update(text)
        # 从"原事件侧"解析日期与标题
        orig_date, time_str, _ = parse_time(before)
        title = extract_title(before, "update")

        if not orig_date:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "请说明要修改哪一天的哪件事",
            }

        events  = fetch(orig_date)
        matches = match_events(events, title, query_time=time_str)
        day_label = humanize_date(orig_date, today)

        if not matches:
            kw_display = f"“{title}”" if title else "相关"
            return {
                "intent": intent,
                "action": "not_found",
                "date":   orig_date,
                "title":  title,
                "speech": f"{day_label}没有找到{kw_display}的安排",
            }

        # 从"新时间侧"解析新日期/时间
        new_date = new_time = None
        if after:
            new_date, new_time, _ = parse_time(after)
        # 同时尝试解析相对时间差（"推迟一小时" / "提前30分钟"）
        delta_minutes = parse_relative_delta(after or text)

        def make_proposal(ev: Dict[str, Any]) -> Dict[str, Any]:
            """为单个事件生成修改提案（含 new_date / new_time）。"""
            nt = _compute_new_time(ev, new_date, new_time, kw, delta_minutes)
            return {**ev, "new_date": nt["event_date"], "new_time": nt["event_time"]}

        # 单条 → 直接弹修改确认
        if len(matches) == 1:
            ev = matches[0][0]
            p  = make_proposal(ev)
            return {
                "intent":   intent,
                "action":   "confirm_update",
                "event":    ev,
                "new_date": p["new_date"],
                "new_time": p["new_time"],
                "speech": (
                    f"要把{ev['title']}从"
                    f"{humanize_date(ev['event_date'], today)}"
                    f"{humanize_time(ev['event_time'])}"
                    f"改到"
                    f"{humanize_date(p['new_date'], today) if p['new_date'] else ''}"
                    f"{humanize_time(p['new_time'])}吗？"
                ),
            }

        # 多条 → 消歧（每条候选都附带提案）
        candidates = [make_proposal(ev) for ev, _ in matches]
        return {
            "intent":     intent,
            "action":     "disambiguate_update",
            "date":       orig_date,
            "candidates": candidates,
            "speech":     f"找到 {len(matches)} 个匹配，请选择要修改哪一个",
        }

    # 兜底（理论上不会到这里）
    return {"intent": intent, "action": "not_found", "speech": "暂不支持该指令"}


# 别名（兼容 Day3 文档里的 route 调用方式）
route = handle_command

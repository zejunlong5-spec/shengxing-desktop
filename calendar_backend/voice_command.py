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
    plan_trip             → 跳转行程安排（含起始/终止/日期参数）
    need_trip_info        → 提示用户补充行程信息
    prefill_create        → 打开预填创建表单
    show_date             → 展示查询结果
    confirm_delete        → 弹单条事件删除确认框
    batch_confirm_delete → 多条事件逐个弹窗确认删除（只给时间不给标题时）
    disambiguate_delete  → 展示多候选，让用户选择要删哪个
    confirm_update       → 弹修改确认框（含新日期/时间预览）
    batch_confirm_update → 多条事件逐个弹窗确认修改
    disambiguate_update  → 展示多候选，让用户选择要改哪个
    need_time            → 提示用户补充日期信息
    not_found            → 该日期/关键词无匹配事件

依赖（parse_time / fetch / speak）均可注入，脱离重型依赖可直接单测。
"""

from datetime import datetime, timedelta
from typing import Optional, Callable, Dict, Any, List
import re

from intent import (
    detect_intent,
    extract_title,
    extract_trip_params,
    split_update,
    parse_relative_delta,
)
from match_resolver import resolve_matches, build_speech
from utils.text_utils import ChineseNumberParser, DateTimeHumanizer
from utils.speech_utils import query_speech

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

# ── 向后兼容别名 ─────────────────────────────────────────────────────────
humanize_time = DateTimeHumanizer.time
humanize_date = DateTimeHumanizer.date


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

    # 日期。今晚/明晚/今早/明早也明确给出了日期。
    if "大后天" in text:
        date_str = (now + timedelta(days=3)).strftime("%Y-%m-%d")
    elif "后天" in text:
        date_str = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    elif "明天" in text or "明日" in text or "明晚" in text or "明早" in text:
        date_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    elif any(w in text for w in ("今天", "今日", "今晚", "今夜", "今早")):
        date_str = now.strftime("%Y-%m-%d")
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
    # [午晨上] 的 "上" 用于匹配 "早上"、"晚上"
    m_t = re.search(
        r"([上下早晚中凌]?[午晨上]?)([一两三四五六七八九十\d]+)\s*点([半一两三四五六七八九十\d]*分?)",
        text
    )
    if m_t:
        period  = m_t.group(1)
        h_raw   = m_t.group(2)
        min_raw = m_t.group(3)
        h = int(h_raw) if h_raw.isdigit() else (ChineseNumberParser.parse(h_raw) or 0)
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


# ── 多天日期解析（供 trip 意图使用）───────────────────────────────────────
_CN_NUM_MAP = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}


def _parse_multi_day(text: str, today: datetime) -> list:
    """解析多天表达，返回日期列表；无匹配时返回空列表。"""
    import re

    if re.search(r"明后", text):
        return [(today + timedelta(days=i+1)).strftime("%Y-%m-%d") for i in range(2)]
    if re.search(r"今明", text):
        return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(2)]
    if re.search(r"这两天", text):
        return [today.strftime("%Y-%m-%d"), (today + timedelta(days=1)).strftime("%Y-%m-%d")]
    if re.search(r"后天.*大后天|大后天.*后天", text):
        return [(today + timedelta(days=2)).strftime("%Y-%m-%d"),
                (today + timedelta(days=3)).strftime("%Y-%m-%d")]

    m = re.search(r"(接下来|未来|这|最近|往后|后面)?\s*([\d一二两三四五六七八九十]+)\s*天", text)
    if m:
        raw_n = m.group(2)
        n = min(int(raw_n) if raw_n.isdigit() else _CN_NUM_MAP.get(raw_n, 1), 7)
        if n >= 2:
            return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]

    if re.search(r"这几天|几天", text):
        return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(3)]

    return []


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
      "intent": "trip|add|query|delete|update",
      "action": "plan_trip|need_trip_info|
                  prefill_create|show_date|confirm_delete|
                  disambiguate_delete|confirm_update|
                  disambiguate_update|need_time|not_found",
      "speech": "<可播报/toast 文案>",
      # 各 action 附带字段：
      # plan_trip       : from_station, to_station, from_city, to_city, date, time
      # need_trip_info  : from_station, to_station, date (部分缺失)
      # prefill_create  : title, date, time, method
      # show_date       : date, events
      # confirm_delete  : date, event            ← 单条匹配
      # disambiguate_delete : date, candidates  ← 多条匹配
      # confirm_update  : event, new_date, new_time
      # disambiguate_update : date, candidates（每条含 new_date/new_time）
      # need_time       : title（部分提取）
      # not_found       : date, title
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
    # 行程安排（Day5 新增）：提取起始地址+终止地址+时间 → 跳转行程规划
    # ════════════════════════════════════════════════════════════════════════
    if intent == "trip":
        date_str, time_str, method = parse_time(text)
        if not date_str:
            date_str, time_str, _ = _default_parse_time(text)

        # extract_trip_params 内部已调用 resolve_station 做站名解析 + period提取
        trip_params = extract_trip_params(text, date_str=date_str, time_str=time_str)
        from_station = trip_params.get("from_station")
        to_station   = trip_params.get("to_station")
        from_city    = trip_params.get("from_city")
        to_city      = trip_params.get("to_city")
        period       = trip_params.get("period", "any")

        # ── 缺失 from_station：默认 home_city ──
        if not from_station and to_station:
            try:
                from agenda.travel import resolve_station, DEFAULT_HOME_CITY
                from_station, from_city, _ = resolve_station(DEFAULT_HOME_CITY)
            except Exception:
                pass

        # ── 缺参数：引导用户补充 ──
        if not date_str and not to_station:
            return {
                "intent": "trip",
                "action": "need_trip_info",
                "from_station": from_station,
                "to_station":   to_station,
                "from_city":    from_city,
                "to_city":      to_city,
                "date":         date_str,
                "time":         time_str,
                "period":       period,
                "speech": "请说明出发地、目的地和日期，比如'明天从上海到北京的高铁'",
            }

        # ── 有日期但缺目的地 ──
        if not to_station:
            day_label = DateTimeHumanizer.date(date_str, today) if date_str else ""
            return {
                "intent": "trip",
                "action": "need_trip_info",
                "from_station": from_station,
                "to_station":   to_station,
                "from_city":    from_city,
                "to_city":      to_city,
                "date":         date_str,
                "time":         time_str,
                "period":       period,
                "speech": f"想查{day_label}去哪里的车票呢？请说一下目的地",
            }

        # ── 缺日期（有目的地）→ 默认今天 ──
        if not date_str:
            date_str = today.strftime("%Y-%m-%d")

        # ── 多天解析 ──
        dates = _parse_multi_day(text, today) or [date_str]

        if len(dates) >= 2:
            day_label = f"{DateTimeHumanizer.date(dates[0], today)}至{DateTimeHumanizer.date(dates[-1], today)}共{len(dates)}天"
        else:
            day_label = DateTimeHumanizer.date(date_str, today)
        from_label  = from_city or from_station or "出发地"
        to_label    = to_city or to_station or "目的地"

        return {
            "intent":       "trip",
            "action":       "plan_trip",
            "from_station": from_station,
            "to_station":   to_station,
            "from_city":    from_city,
            "to_city":      to_city,
            "date":         date_str,
            "dates":        dates,
            "time":         time_str,
            "period":       period,
            "method":       method,
            "speech":       f"正在查询{day_label}从{from_label}到{to_label}的车次，"
                            f"将自动添加到出行计划",
        }

    # ════════════════════════════════════════════════════════════════════════
    # 查询：只读，直接播报
    # ════════════════════════════════════════════════════════════════════════
    if intent == "query":
        date_str, _, _ = parse_time(text)
        if not date_str:
            date_str, _, _ = _default_parse_time(text)
        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "speech": "请说明要查询哪一天的安排",
            }
        events = fetch(date_str)
        speech = query_speech(date_str, events, today)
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
        if not date_str:
            date_str, time_str, _ = _default_parse_time(text)
        title = extract_title(text, "add")
        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "没识别到时间，请手动选择日期",
            }
        day_label  = DateTimeHumanizer.date(date_str, today)
        time_label = DateTimeHumanizer.time(time_str) if time_str else ""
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
        # 回退：dateparser 对含噪声文本可能失败，用内置规则兜底
        if not date_str:
            date_str, time_str, _ = _default_parse_time(text)
        title = extract_title(text, "delete")

        if not date_str:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "请说明要取消哪一天的安排",
            }

        events = fetch(date_str)
        result = resolve_matches(events, title, "delete", today,
                                 date_str=date_str, time_str=time_str)
        speech = build_speech(result, "delete")
        return {"intent": intent, **result, "speech": speech}

    # ════════════════════════════════════════════════════════════════════════
    # 修改：split_update → 模糊匹配 → 计算新时间 → 确认 / 消歧
    # ════════════════════════════════════════════════════════════════════════
    if intent == "update":
        before, after, kw = split_update(text)
        # 从"原事件侧"解析日期与标题
        orig_date, orig_time, _ = parse_time(before)
        # 回退：dateparser 对含噪声文本可能失败，用内置规则兜底
        if not orig_date:
            orig_date, orig_time, _ = _default_parse_time(before)
        title = extract_title(before, "update")

        if not orig_date:
            return {
                "intent": intent,
                "action": "need_time",
                "title":  title,
                "speech": "请说明要修改哪一天的哪件事",
            }

        events = fetch(orig_date)
        new_date = new_time = None
        if after:
            new_date, new_time, _ = parse_time(after)
        delta_minutes = parse_relative_delta(after or text)

        result = resolve_matches(
            events, title, "update", today, date_str=orig_date,
            time_str=orig_time,
            new_date=new_date, new_time=new_time,
            delta_minutes=delta_minutes, update_kw=kw,
        )
        speech = build_speech(result, "update")
        return {"intent": intent, **result, "speech": speech}

    # 兜底（理论上不会到这里）
    return {"intent": intent, "action": "not_found", "speech": "暂不支持该指令"}


# 别名（兼容 Day3 文档里的 route 调用方式）
route = handle_command

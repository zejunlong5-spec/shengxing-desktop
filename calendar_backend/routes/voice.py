"""
语音识别路由（Day3 统一管道版）。

一次 POST /api/voice/recognize 完成全链路：
    音频 → 阿里云 ISI → 中文文本
         → LLM 解析（nlp_parser）| 规则兜底（voice_command）
         → 模糊事件匹配（delete / update 时自动搜库）
         → 返回前端直接可用的结构化参数

前端只需一个接口、一次请求，按 action 字段展示不同 UI 即可。
"""

import asyncio
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from loguru import logger

from asr_service import recognize_audio
from crud import fuzzy_search_events, get_events_by_date
from voice_command import handle_command
from utils.text_utils import DateTimeHumanizer
from match_resolver import resolve_matches, build_speech
from tts import synthesize, VOICES
from config import TTS_FORMAT, TTS_VOICE
from metrics import record_voice_metric
from nvda_bridge import try_speak as nvda_try_speak, is_nvda_running

router = APIRouter(prefix="/api/voice", tags=["语音"])


# ── TTS 请求模型 ──────────────────────────────────────────────────
class SynthesizeRequest(BaseModel):
    text:  str = Field(..., min_length=1, max_length=1000, description="要合成的文本")
    voice: str = Field(TTS_VOICE, description="音色名称")
    rate:  float = Field(1.0, ge=0.5, le=2.0, description="语速")


# ── 统一响应包装（与 main.py 的 ok/fail 保持一致）────────────────
def _ok(data: dict, message: str = "成功") -> dict:
    return {"status": "ok", "message": message, "data": data}

def _fail(message: str, code: int = 400):
    """与 response.fail 一致：抛 HTTPException，让前端拿到正确的非 2xx 状态码
    （此前只返回 dict，FastAPI 默认 HTTP 200，语义错误且前端难以区分真失败）。"""
    raise HTTPException(
        status_code=code,
        detail={"status": "error", "message": message, "data": None},
    )


# ── 时间解析辅助（供 LLM 路径使用） ──────────────────────────────
def _parse_time_from_text(text: str) -> Optional[str]:
    """从原始语音文本解析时间字符串，主路径失败则回退内置规则。"""
    if not text:
        return None
    try:
        from time_parser import parse_time
        _, time_str, _ = parse_time(text)
        if time_str:
            return time_str
    except Exception:
        pass
    # 回退：内置简单规则（处理 dateparser 无法解析的含噪声文本）
    try:
        from voice_command import _default_parse_time
        _, time_str, _ = _default_parse_time(text)
        return time_str
    except Exception:
        return None


def _parse_date_from_text(text: str) -> Optional[str]:
    """从原始语音文本解析日期字符串（同 _parse_time_from_text 但取 date 字段）。"""
    if not text:
        return None
    try:
        from time_parser import parse_time
        date_str, _, _ = parse_time(text)
        if date_str:
            return date_str
    except Exception:
        pass
    try:
        from voice_command import _default_parse_time
        date_str, _, _ = _default_parse_time(text)
        return date_str
    except Exception:
        return None


def _parse_relative_date(text: str, today: datetime) -> Optional[str]:
    """
    纯内联相对日期解析——不依赖 time_parser / dateparser，最稳健的兜底。
    处理：今天/明天/后天/大后天/周X/下周X/数字月日（如5月31日/5.31/5-31）
    """
    import re
    from datetime import timedelta

    if not text:
        return None

    # ── 相对日期词（按长度降序，长词优先匹配，避免"后天"截胡"大后天"）──
    day_map = [
        ("大后天", 3), ("大前天", -2),
        ("明天", 1), ("明日", 1),
        ("后天", 2), ("前天", -2),
        ("今天", 0), ("今日", 0),
        ("昨天", -1),
    ]
    for word, offset in day_map:
        if word in text:
            return (today + timedelta(days=offset)).strftime("%Y-%m-%d")

    # ── 周X / 下周X ──
    wk = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
    m = re.search(r"(下周|这周|本周|周|星期)([一二三四五六日天])", text)
    if m:
        is_next = (m.group(1) == "下周")
        target_wd = wk.get(m.group(2), 0)
        delta = (target_wd - today.weekday()) % 7
        if delta == 0 and not is_next:
            delta = 0  # 这周/本周 → 就是今天或未来
        if delta == 0 and is_next:
            delta = 7
        if delta == 0:
            delta = 0  # 当天
        return (today + timedelta(days=delta)).strftime("%Y-%m-%d")

    # ── 数字月日：5月31日 / 5.31 / 5-31 ──
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year
        # 如果月份比当前月小很多（跨年），年份+1
        if month < today.month - 1:
            year += 1
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    m = re.search(r"(\d{1,2})[.\-](\d{1,2})", text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year
        if month < today.month - 1:
            year += 1
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    return None


def _parse_date_range(text: str, today: datetime) -> list:
    """
    解析多天表达，返回日期列表。
    支持："明后两天"、"今明两天"、"三天"、"未来N天"、"这两天" 等。
    若无法识别多天表达，返回空列表。
    """
    import re
    from datetime import timedelta

    if not text:
        return []

    # ── 中文数字映射 ──
    _CN_NUM = {
        "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
        "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    }

    # ── "明后两天" / "明后天" → 明天+后天 ──
    if re.search(r"明后", text):
        n = 2
        return [(today + timedelta(days=i+1)).strftime("%Y-%m-%d") for i in range(n)]

    # ── "今明两天" → 今天+明天 ──
    if re.search(r"今明", text):
        n = 2
        return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]

    # ── "这两天" → 今天+明天（语境一般是最近两天）──
    if re.search(r"这两天", text):
        return [
            today.strftime("%Y-%m-%d"),
            (today + timedelta(days=1)).strftime("%Y-%m-%d"),
        ]

    # ── "后天和大后天" / "后天大后天" → 后天+大后天 ──
    if re.search(r"后天.*大后天|大后天.*后天", text):
        return [
            (today + timedelta(days=2)).strftime("%Y-%m-%d"),
            (today + timedelta(days=3)).strftime("%Y-%m-%d"),
        ]

    # ── "接下来N天" / "未来N天" / "这N天" / "N天" ──
    m = re.search(
        r"(接下来|未来|这|最近|往后|后面)?\s*([\d一二两三四五六七八九十]+)\s*天",
        text
    )
    if m:
        raw_n = m.group(2)
        if raw_n.isdigit():
            n = min(int(raw_n), 7)
        else:
            n = min(_CN_NUM.get(raw_n, 1), 7)
        if n >= 2:
            return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]

    # ── "几天" → 默认3天 ──
    if re.search(r"这几天|几天", text):
        n = 3
        return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]

    return []


# ── 从 LLM ParseResult 提取统一格式 ──────────────────────────────
def _from_parse_result(pr: dict, raw_text: str = "") -> dict:
    """
    把 nlp_parser.parse_with_llm() 返回的 ParseResult 转成统一格式。
    delete / update 时额外做模糊事件匹配，填充 candidates 和 action。

    raw_text: 原始语音识别文本，用于补充解析 LLM delete schema 不含的 time 字段
    """
    intent    = pr.get("intent", "add")
    ambiguity = pr.get("ambiguity")
    method    = pr.get("method", "llm")

    params     = {}
    candidates = []
    action     = "prefill_create"
    speech     = ""
    today      = datetime.now()

    # ── trip（Day5 新增：出行行程安排）────────────────────────────
    if intent == "trip":
        t = pr.get("trip") or {}
        from_station_raw = t.get("from_station")
        to_station_raw   = t.get("to_station")
        date_str         = t.get("date")
        time_str         = t.get("time")
        period           = t.get("period", "any")

        # ── 站名统一解析（城市名 → 默认站）──
        from_city = to_city = None
        try:
            from agenda.travel import resolve_station, DEFAULT_HOME_CITY
            if from_station_raw:
                from_station, from_city, _ = resolve_station(from_station_raw)
            else:
                from_station = None
            if to_station_raw:
                to_station, to_city, _ = resolve_station(to_station_raw)
            else:
                to_station = None
        except Exception:
            from_station = from_station_raw
            to_station   = to_station_raw

        # LLM 的 from_city/to_city 作为 fallback
        if not from_city:
            from_city = t.get("from_city")
        if not to_city:
            to_city = t.get("to_city")

        # ── 缺失 from_station：默认 home_city ──
        if not from_station and to_station:
            try:
                from agenda.travel import resolve_station, DEFAULT_HOME_CITY
                from_station, from_city, _ = resolve_station(DEFAULT_HOME_CITY)
            except Exception:
                pass

        # 最终 fallback：确保 city 不为空
        if not from_city and from_station:
            from_city = from_station
        if not to_city and to_station:
            to_city = to_station

        # ── 多天：优先取 LLM 的 dates，其次规则解析 ──
        dates = list(t.get("dates") or [])
        if not dates and raw_text:
            dates = _parse_date_range(raw_text, today)[:4]

        # ── 缺日期 → 从原始语音文本补充 ──
        if not date_str:
            date_str = _parse_date_from_text(raw_text)

        # ── 动作判定 ──
        if not date_str and not to_station:
            action = "need_trip_info"
            speech = "请说明出发地、目的地和日期，比如'明天从上海到北京的高铁'"
        elif not to_station:
            action = "need_trip_info"
            d_label = DateTimeHumanizer.date(date_str, today) if date_str else ""
            speech  = f"想查{d_label}去哪里的车票呢？请说一下目的地"
        elif not date_str:
            date_str = today.strftime("%Y-%m-%d")
            action   = "plan_trip"
            from_label = from_city or from_station or "出发地"
            to_label   = to_city or to_station or "目的地"
            speech     = f"正在查询从{from_label}到{to_label}的车次，将自动添加到出行计划"
        else:
            action = "plan_trip"
            from_label = from_city or from_station or "出发地"
            to_label   = to_city or to_station or "目的地"
            if len(dates) >= 2:
                d_label = f"{DateTimeHumanizer.date(dates[0], today)}至{DateTimeHumanizer.date(dates[-1], today)}共{len(dates)}天"
            else:
                d_label = DateTimeHumanizer.date(date_str, today)
            speech     = f"正在查询{d_label}从{from_label}到{to_label}的车次，将自动添加到出行计划"

        # ── dates fallback ──
        if not dates:
            dates = [date_str]

        params = {
            "from_station": from_station,
            "to_station":   to_station,
            "from_city":    from_city,
            "to_city":      to_city,
            "date":         date_str,
            "dates":        dates,
            "time":         time_str,
            "period":       period or "any",
        }

    # ── add ──────────────────────────────────────────────────────
    elif intent == "add":
        add = pr.get("add") or {}
        params = {
            "date":        add.get("date"),
            "time":        add.get("time"),
            "title":       add.get("title", ""),
            "description": add.get("description", ""),
        }
        action = "prefill_create"
        d_label = DateTimeHumanizer.date(params["date"], today) if params["date"] else ""
        t_label = DateTimeHumanizer.time(params["time"])         if params["time"] else ""
        speech  = f"识别为{d_label}{t_label}{params['title']}，请确认"

    # ── query ─────────────────────────────────────────────────────
    elif intent == "query":
        q = pr.get("query") or {}
        params = {
            "start_date": q.get("start_date"),
            "end_date":   q.get("end_date"),
            "keyword":    q.get("keyword"),
        }
        action = "show_date"
        if params["start_date"] == params["end_date"] and params["start_date"]:
            speech = f"正在查询{DateTimeHumanizer.date(params['start_date'], today)}的安排"
        elif params["keyword"]:
            speech = f"正在搜索「{params['keyword']}」相关日程"
        else:
            speech = "正在查询日程"

    # ── delete ────────────────────────────────────────────────────
    elif intent == "delete":
        d = pr.get("delete") or {}
        date_str   = d.get("date")
        keyword    = d.get("keyword") or ""
        query_time = d.get("search_time")        # LLM 提取的时间（可选）
        params     = {"date": date_str, "keyword": keyword, "search_time": query_time}

        # 从原始语音文本补充解析时间（LLM delete schema 不含 time）
        time_str = _parse_time_from_text(raw_text)

        # 仅标题无时间 → 默认今天
        if not date_str and keyword:
            date_str = today.strftime("%Y-%m-%d")

        if not date_str:
            action = "need_time"
            speech = "请说明要取消哪一天的安排"
        else:
            events = get_events_by_date(date_str)
            result = resolve_matches(events, keyword, "delete", today,
                                     date_str=date_str, time_str=time_str)
            action = result["action"]
            candidates = result.get("candidates", [])
            if result.get("event"):
                candidates = [result["event"]]
            speech = build_speech(result, "delete")

    # ── update ────────────────────────────────────────────────────
    elif intent == "update":
        u = pr.get("update") or {}
        search_date = u.get("search_date")
        keyword     = u.get("keyword") or ""
        query_time  = u.get("search_time")       # LLM 提取的原事件时间（可选）
        new_date    = u.get("new_date")
        new_time    = u.get("new_time")
        new_title   = u.get("new_title")
        params = {
            "search_date": search_date,
            "keyword":     keyword,
            "search_time": query_time,
            "new_date":    new_date,
            "new_time":    new_time,
            "new_title":   new_title,
        }

        # 从原始语音文本补充解析原始事件时间
        time_str = _parse_time_from_text(raw_text)

        # 仅标题无时间 → 默认今天
        if not search_date and keyword:
            search_date = today.strftime("%Y-%m-%d")

        if not search_date:
            action = "need_time"
            speech = "请说明要修改哪一天的哪件事"
        else:
            events = get_events_by_date(search_date)
            result = resolve_matches(
                events, keyword, "update", today, date_str=search_date,
                time_str=time_str,
                new_date=new_date, new_time=new_time, new_title=new_title,
            )
            action = result["action"]
            candidates = result.get("candidates", [])
            if result.get("event"):
                candidates = [result["event"]]
            speech = build_speech(result, "update")

    return {
        "intent":     intent,
        "action":     action,
        "params":     params,
        "candidates": candidates,
        "speech":     speech,
        "ambiguity":  ambiguity,
        "method":     method,
    }


def _extract_vc_params(vc: dict) -> dict:
    """
    从 voice_command 的返回值里提取 params 字典。
    voice_command 各 action 的附带字段不统一，这里做归一化。
    """
    intent = vc.get("intent")
    if intent == "trip":
        return {
            "from_station": vc.get("from_station"),
            "to_station":   vc.get("to_station"),
            "from_city":    vc.get("from_city"),
            "to_city":      vc.get("to_city"),
            "date":         vc.get("date"),
            "dates":        vc.get("dates", []),
            "time":         vc.get("time"),
            "period":       vc.get("period", "any"),
        }
    if intent == "add":
        return {
            "date":        vc.get("date"),
            "time":        vc.get("time"),
            "title":       vc.get("title", ""),
            "description": "",
        }
    if intent == "query":
        return {
            "start_date": vc.get("date"),
            "end_date":   vc.get("date"),
            "keyword":    None,
        }
    if intent == "delete":
        ev = vc.get("event") or {}
        return {
            "date":    vc.get("date"),
            "keyword": ev.get("title", ""),
        }
    if intent == "update":
        ev = vc.get("event") or {}
        return {
            "search_date": ev.get("event_date"),
            "keyword":     ev.get("title", ""),
            "new_date":    vc.get("new_date"),
            "new_time":    vc.get("new_time"),
            "new_title":   None,
        }
    return {}


# ════════════════════════════════════════════════════════════════════
#  纯 ASR 接口（语音唤醒专用）：只返回识别文本，不做 NLP、不弹提示
# ════════════════════════════════════════════════════════════════════

@router.post("/asr")
async def voice_asr(file: UploadFile = File(...)):
    """
    纯语音识别（唤醒词检测专用）。
    与 /recognize 的区别：空文本也返回 status=ok（data.text=""），
    不触发前端全局错误提示，不跑 NLP 解析，供前端轮询唤醒使用。
    """
    started = time.perf_counter()
    audio_bytes = await file.read()
    try:
        asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"ASR(wake) 失败: {e}")
        record_voice_metric("wake_asr", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _ok({"text": "", "confidence": 0.0}, "识别失败")

    text = (asr.text or "").strip()
    conf = float(getattr(asr, "confidence", 0.0) or 0.0)
    logger.info(f"ASR(wake) 识别: {text!r}  conf={conf:.2f}")
    record_voice_metric("wake_asr", success=bool(text),
                        latency_ms=(time.perf_counter() - started) * 1000)
    return _ok({"text": text, "confidence": conf})


@router.post("/asr-partial")
async def voice_asr_partial(file: UploadFile = File(...)):
    """录音中途的部分识别：返回当前已识别文本，供前端检测「我说完了」等结束短语。

    - 只跑本地 Vosk（离线、低延迟），不做 NLP、不触发全局错误提示；
    - 空文本 / 失败都返回 status=ok data.text=""，前端轮询时静默忽略；
    - 前端发 16kHz/16bit/单声道 WAV，_to_pcm 走内置 wave 直提，无需 ffmpeg。
    """
    audio_bytes = await file.read()
    try:
        from local_asr import recognize_partial
        text = await asyncio.to_thread(recognize_partial, audio_bytes)
    except Exception as e:
        logger.warning(f"asr-partial 失败: {e}")
        return _ok({"text": ""})
    text = (text or "").strip()
    if text:
        logger.debug(f"asr-partial: {text!r}")
    return _ok({"text": text})


# ════════════════════════════════════════════════════════════════════
#  核心路由：语音识别 → 结构化参数（一次请求全搞定）
# ════════════════════════════════════════════════════════════════════

@router.post("/recognize")
async def voice_recognize(file: UploadFile = File(...)):
    """
    语音识别 → 结构化参数，一次返回前端直接可用的数据。

    响应示例（add）：
    {
      "status": "ok",
      "data": {
        "text":       "明天早上十点，我要去看演唱会。",
        "confidence": 1.0,
        "intent":     "add",
        "action":     "prefill_create",
        "params":     {"date":"2026-05-31","time":"10:00",
                       "title":"看演唱会","description":""},
        "candidates": [],
        "speech":     "识别为明天上午10点看演唱会，请确认",
        "ambiguity":  null,
        "method":     "llm"
      }
    }

    响应示例（delete 命中单条）：
    {
      "data": {
        "text":       "取消明天的开会",
        "intent":     "delete",
        "action":     "confirm_delete",
        "params":     {"date":"2026-05-31","keyword":"开会"},
        "candidates": [{"id":20,"title":"部门开会","event_time":"09:00",...}],
        "speech":     "要删除明天上午9点的部门开会吗？"
      }
    }
    """
    # ── Step 1：ASR ───────────────────────────────────────────────
    started = time.perf_counter()
    audio_bytes = await file.read()
    try:
        asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"ASR 失败: {e}")
        record_voice_metric("recognize", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail(f"语音识别失败：{e}")

    text = (asr.text or "").strip()
    logger.info(f"ASR 识别: {text!r}  conf={asr.confidence:.2f}")

    if not text:
        record_voice_metric("recognize", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail("未识别到内容，请重新录音")

    # ── Step 2：NLP 解析（LLM 主路径）────────────────────────────
    structured = None
    try:
        from nlp_parser import parse_with_llm
        pr = await parse_with_llm(text)
        structured = _from_parse_result(pr, raw_text=text)
        logger.info(f"LLM 解析: intent={structured['intent']}  "
                    f"action={structured['action']}")
    except Exception as e:
        logger.warning(f"LLM 解析失败，切换规则兜底: {e}")

    # ── Step 3：规则兜底（voice_command）─────────────────────────
    if structured is None:
        try:
            from time_parser import parse_time
        except ImportError:
            parse_time = None          # voice_command 内部有默认 fallback

        vc_result  = handle_command(text, parse_time=parse_time)
        structured = {
            "intent":     vc_result.get("intent"),
            "action":     vc_result.get("action"),
            "params":     _extract_vc_params(vc_result),
            "candidates": vc_result.get("candidates", []),
            "speech":     vc_result.get("speech", ""),
            "ambiguity":  None,
            "method":     "rule",
        }
        logger.info(f"规则兜底: intent={structured['intent']}  "
                    f"action={structured['action']}")

    # ── Step 4：组装最终响应 ──────────────────────────────────────
    record_voice_metric(
        "recognize",
        intent=structured.get("intent"),
        action=structured.get("action"),
        method=structured.get("method"),
        confidence=asr.confidence,
        latency_ms=(time.perf_counter() - started) * 1000,
        success=True,
    )
    return _ok({
        "text":       text,
        "confidence": asr.confidence,
        **structured,
    }, message="识别成功")


# ════════════════════════════════════════════════════════════════════
#  Day5 行程语音：专用端点（与主语音识别类分开 + 返回扁平格式）
# ════════════════════════════════════════════════════════════════════

def _from_trip_result(pr: dict, raw_text: str = "") -> dict:
    """
    从 LLM/规则结果中提取扁平 trip 格式。
    与 _from_parse_result 不同：返回字段直接在顶层，无 intent/candidates/ambiguity。

    返回：{ action, from_station, to_station, from_city, to_city,
             date, time, period, speech, method }
    """
    today = datetime.now()

    t = pr.get("trip") or {}
    from_station_raw = t.get("from_station")
    to_station_raw   = t.get("to_station")
    date_str         = t.get("date")
    time_str         = t.get("time")
    period           = t.get("period", "any")
    method           = pr.get("method", "llm")

    # ── 站名统一解析 ──
    from_station = from_city = None
    to_station   = to_city   = None
    try:
        from agenda.travel import resolve_station, DEFAULT_HOME_CITY
        if from_station_raw:
            from_station, from_city, _ = resolve_station(from_station_raw)
        if to_station_raw:
            to_station, to_city, _ = resolve_station(to_station_raw)
    except Exception:
        from_station = from_station_raw
        to_station   = to_station_raw

    # LLM 的 from_city/to_city 作为 fallback
    if not from_city:
        from_city = t.get("from_city")
    if not to_city:
        to_city = t.get("to_city")

    # ── 缺失 from_station：默认 home_city ──
    if not from_station and to_station:
        try:
            from agenda.travel import resolve_station, DEFAULT_HOME_CITY
            from_station, from_city, _ = resolve_station(DEFAULT_HOME_CITY)
        except Exception:
            pass

    # 最终 fallback
    if not from_city and from_station:
        from_city = from_station
    if not to_city and to_station:
        to_city = to_station

    # ── 多天：优先取 LLM 的 dates 数组，其次规则解析 ──
    dates = list(t.get("dates") or [])  # LLM 可能输出 dates 数组
    if not dates and raw_text:
        dates = _parse_date_range(raw_text, today)[:4]  # 最多 4 天

    # ── 日期：优先从原始语音文本解析（相对日期词如"明天"比 LLM 更可靠）──
    if raw_text:
        parsed = _parse_relative_date(raw_text, today) or _parse_date_from_text(raw_text)
        if parsed:
            date_str = parsed  # 文本中的相对日期覆盖 LLM 返回值
    if not date_str:
        date_str = today.strftime("%Y-%m-%d")

    # ── 多天 fallback：dates 为空但 date 不为空时，dates = [date] ──
    if not dates:
        dates = [date_str]

    # ── 动作判定 ──
    if not to_station:
        action = "need_trip_info"
        from_label = from_city or from_station or "出发地"
        speech = f"想查去哪里的车票呢？请说一下目的地（当前出发地：{from_label}）"
    else:
        action = "plan_trip"
        from_label = from_city or from_station or "出发地"
        to_label   = to_city or to_station or "目的地"
        if len(dates) >= 2:
            d_label = f"{DateTimeHumanizer.date(dates[0], today)}至{DateTimeHumanizer.date(dates[-1], today)}共{len(dates)}天"
        else:
            d_label = DateTimeHumanizer.date(date_str, today)
        speech = f"正在查询{d_label}从{from_label}到{to_label}的车次，将自动添加到出行计划"

    return {
        "action":        action,
        "from_station":  from_station,
        "to_station":    to_station,
        "from_city":     from_city,
        "to_city":       to_city,
        "date":          date_str,
        "dates":         dates,
        "time":          time_str,
        "period":        period or "any",
        "speech":        speech,
        "method":        method,
    }


@router.post("/recognize-trip")
async def voice_recognize_trip(file: UploadFile = File(...)):
    """
    行程语音专用端点 —— 与主语音 /recognize 使用不同的识别类 + 返回扁平格式。

    管道：
      音频 → 阿里云 ISI → 中文文本
           → Trip-only LLM (nlp_parser.parse_trip_with_llm)
           → 规则兜底 (voice_command.handle_command 仅取 trip 分支)
           → _from_trip_result 扁平化
           → 返回前端直接可用的 trip 字段

    返回格式（扁平，无 intent/candidates/ambiguity）：
    {
      "status": "ok",
      "data": {
        "text":        "明天从上海到北京",
        "confidence":  0.95,
        "action":      "plan_trip",
        "from_station":"上海虹桥", "to_station":"北京南",
        "from_city":   "上海",     "to_city":   "北京",
        "date":        "2026-06-01","time": null, "period":"any",
        "speech":      "正在查询...",
        "method":      "llm"
      }
    }
    """
    # ── Step 1：ASR ──
    started = time.perf_counter()
    audio_bytes = await file.read()
    try:
        asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"Trip ASR 失败: {e}")
        record_voice_metric("trip", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail(f"语音识别失败：{e}")

    text = (asr.text or "").strip()
    logger.info(f"Trip ASR 识别: {text!r}  conf={asr.confidence:.2f}")

    if not text:
        record_voice_metric("trip", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail("未识别到内容，请重新录音")

    # ── Step 2：Trip-only LLM 解析（主路径）──
    result = None
    try:
        from nlp_parser import parse_trip_with_llm
        pr = await parse_trip_with_llm(text)
        result = _from_trip_result(pr, raw_text=text)
        logger.info(f"Trip LLM 解析: action={result['action']}  "
                    f"from={result.get('from_station')} to={result.get('to_station')}")
    except Exception as e:
        logger.warning(f"Trip LLM 解析失败，切换规则兜底: {e}")

    # ── Step 3：规则兜底 ──
    if result is None:
        try:
            from time_parser import parse_time
        except ImportError:
            parse_time = None

        vc_result = handle_command(text, parse_time=parse_time)
        # 仅取 trip 意图；非 trip 时也按 trip 处理（因为这是行程专用端点）
        result = _from_trip_result(
            {"trip": {
                "from_station": vc_result.get("from_station"),
                "to_station":   vc_result.get("to_station"),
                "from_city":    vc_result.get("from_city"),
                "to_city":      vc_result.get("to_city"),
                "date":         vc_result.get("date"),
                "time":         vc_result.get("time"),
                "period":       vc_result.get("period", "any"),
            }, "method": "rule"},
            raw_text=text,
        )
        logger.info(f"Trip 规则兜底: action={result['action']}")

    # ── Step 4：组装扁平响应 ──
    record_voice_metric(
        "trip",
        intent="trip",
        action=result.get("action"),
        method=result.get("method"),
        confidence=asr.confidence,
        latency_ms=(time.perf_counter() - started) * 1000,
        success=True,
    )
    return _ok({
        "text":          text,
        "confidence":    asr.confidence,
        "action":        result["action"],
        "from_station":  result.get("from_station"),
        "to_station":    result.get("to_station"),
        "from_city":     result.get("from_city"),
        "to_city":       result.get("to_city"),
        "date":          result.get("date"),
        "dates":         result.get("dates", []),
        "time":          result.get("time"),
        "period":        result.get("period", "any"),
        "speech":        result["speech"],
        "method":        result["method"],
    }, message="出行识别成功")


# ════════════════════════════════════════════════════════════════════
#  TTS（文本→语音）
# ════════════════════════════════════════════════════════════════════

@router.post("/synthesize")
def voice_synthesize(body: SynthesizeRequest):
    """文本 → 语音合成。"""
    try:
        audio_bytes = synthesize(
            text=body.text,
            voice=body.voice,
            rate=body.rate,
        )
    except (ValueError, RuntimeError) as e:
        return _fail(str(e))

    # edge-tts 返回 mp3，SAPI 兜底返回 wav；按魔数判定，避免 Content-Type 与实际不符导致浏览器拒播
    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        media_type = "audio/wav"
    elif TTS_FORMAT == "pcm":
        media_type = "audio/l16;rate=22050"
    else:
        media_type = "audio/mpeg"

    return Response(
        content=audio_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": "inline",
            "X-TTS-Voice": body.voice,
        },
    )


class NvdaSpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)


@router.post("/nvda-speak")
def voice_nvda_speak(body: NvdaSpeakRequest):
    """若用户运行了 NVDA 屏幕阅读器，让 NVDA 朗读 text。

    前端：spoken=true 时不再请求/播放自有 TTS 音频（盲人用熟悉的 NVDA 语音）。
    未安装 NVDA 或朗读失败时 spoken=false，前端回退正常 TTS 流程。
    """
    spoken = False
    available = False
    try:
        available = bool(is_nvda_running())
        if available:
            spoken = bool(nvda_try_speak(body.text))
    except Exception as e:
        logger.warning(f"nvda-speak 失败: {e}")
    return _ok({"spoken": spoken, "nvda_available": available})


@router.get("/voices")
def voice_list():
    """获取可用音色列表。"""
    voice_list = [
        {"id": k, "name": v.split("（")[0], "description": v}
        for k, v in VOICES.items()
    ]
    return _ok(voice_list)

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
import json
import re
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, UploadFile, File, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field
from loguru import logger

from asr_service import recognize_audio, transcribe_caption, transcribe_caption_partial, get_asr_pipeline_status


def _normalize_dialect_text(text: str) -> str:
    """ASR 文本出门前先做方言归一（湖北话/粤语/川渝等常用词 → 普通话）。

    以前只在 /agent/chat 的 run_agent 里归一，/voice/asr 返回给桌宠的原文还是方言，
    导致低置信度反问、确认词判断（要得/中）、行程识别都看不懂。这里统一收口。
    任何异常都原样返回，绝不影响语音主链路。
    """
    if not text:
        return text
    try:
        from agent.agent import normalize_dialect
        out = normalize_dialect(text)
        if out != text:
            logger.info(f"方言归一(ASR): {text!r} -> {out!r}")
        return out
    except Exception as e:  # noqa: BLE001
        logger.debug(f"方言归一跳过: {e}")
        return text
from crud import fuzzy_search_events, get_events_by_date
from voice_command import handle_command
from utils.text_utils import DateTimeHumanizer
from match_resolver import resolve_matches, build_speech
from tts import synthesize, VOICES
from config import TTS_FORMAT, TTS_VOICE
from metrics import record_voice_metric
from nvda_bridge import (
    try_speak as nvda_try_speak,
    cancel_speech as nvda_cancel_speech,
    release_speech as nvda_release_speech,
    is_nvda_running,
)

router = APIRouter(prefix="/api/voice", tags=["语音"])


def _caption_vad_rejected(audio_bytes: bytes) -> bool:
    """实时字幕专用：Silero VAD 明确判定「整段无人声」（纯音乐/纯伴奏/噪声）。

    只对 >=0.8s 且 detected=False 的片段返回 True；短句和 VAD 不可用/异常时不拦截，
    避免误伤「好」「嗯」这类短回应，也不影响正常语音识别链路。
    """
    try:
        from vad_service import analyze_bytes
        # 字幕允许更宽松的人声判定（0.35），避免漏掉轻声/演唱；纯伴奏仍会被拒绝，
        # 即使偶发漏放也会因云端空结果不再回退本地而不会输出幻觉字。
        info = analyze_bytes(audio_bytes, threshold=0.35, min_speech_ms=150, min_silence_ms=300)
        return bool(info.get("available")) and info.get("rejected") is True
    except Exception as e:  # noqa: BLE001
        logger.debug(f"字幕 VAD 预检跳过: {e}")
        return False

# ── multipart 安全硬限（防 native crash / OOM）──
# 最大音频：50 MB（正常录音 10 分钟 16kHz/16bit WAV ≈ 19 MB，50 MB 留足余量）
_MAX_AUDIO_SIZE = 50 * 1024 * 1024

# 合法音频格式 magic bytes（严格集合：只有文件头匹配才放行）
# 这些是 PyAV/ffmpeg 都能正确识别的最小集合，去掉了 webm/speex/AMR 等非标准头
# 或 EBML body 中才出现的字符串（开头不会出现）。
_VALID_AUDIO_MAGIC = (
    b"RIFF",                 # WAV (16k/16bit/mono 直接 wave 提取，不走 ffmpeg/PyAV)
    b"OggS",                 # OGG / OPUS
    b"fLaC",                 # FLAC
    b"\xff\xfb",             # MP3 MPEG1 layer 3
    b"\xff\xf3",             # MP3 MPEG2 layer 3
    b"\xff\xf2",             # MP3 MPEG2.5 layer 3
    b"\x00\x00\x00\x18ftyp", # MP4/M4A (ftyp box 短 size)
    b"\x00\x00\x00\x20ftyp", # MP4 (ftyp box 长 size)
    b"\x1a\x45\xdf\xa3",     # WebM/WEBA/MKV EBML header (开头就是 EBML magic)
    b"\x30\x26\xb2\x75",     # WMA ASF header
)


def _validate_multipart(audio_bytes: bytes, endpoint: str) -> None:
    """multipart 入口硬校验（strict 模式）。

    ❌ 空文件 → 400
    ❌ >50 MB → 413 （防 OOM + 拒绝 DoS）
    ❌ magic bytes 不匹配 → 415（严格拦畸形输入，不穿透到 native 层）

    为什么 strict？faster-whisper C++ / PyAV / ffmpeg 原生扩展
    对畸形格式头（哪怕只有 magic bytes 伪装对了但 body 是垃圾）
    都会直接 segfault/abort——Python except Exception 接不住 native signal。
    入口多拦一层 = 后端多活一次。
    """
    if not audio_bytes:
        raise HTTPException(status_code=400, detail=f"{endpoint}: 空音频")
    n = len(audio_bytes)
    if n > _MAX_AUDIO_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"{endpoint}: 音频过大 {n/1024/1024:.1f}MB > 50MB",
        )
    # strict magic bytes —— 前 8 字节匹配任一已知格式
    head = audio_bytes[:8]
    if not any(head.startswith(m) for m in _VALID_AUDIO_MAGIC):
        raise HTTPException(
            status_code=415,
            detail=f"{endpoint}: 未识别音频格式 head={head!r} size={n}",
        )


# ── TTS 请求模型 ──────────────────────────────────────────────────
class SynthesizeRequest(BaseModel):
    text:  str = Field(..., min_length=1, max_length=1000, description="要合成的文本")
    voice: str = Field(TTS_VOICE, description="音色名称")
    rate:  float = Field(1.0, ge=0.5, le=2.0, description="语速")
    prefer_local: bool = Field(False, description="true 时优先本地 SAPI 秒出声（识物/表情/手势同步播报用）")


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


def _trip_mode_from_text(raw_text: str) -> str:
    """只在明确航空语境走机场表，避免“机场”作为目的地时误查火车站。"""
    return "airport" if re.search(r"机票|航班|飞机场|机场|航空|飞回|飞到|飞[\u4e00-\u9fffA-Za-z]", raw_text or "") else "train"


def _resolve_trip_place(raw: str, mode: str = "train"):
    """返回 (标准站名, 城市, 代码, 国家)；歧义/未知返回 None。"""
    if not raw:
        return None
    try:
        from crud import resolve_station_query
        if mode == "airport":
            result = resolve_station_query(raw, station_type="airport")
            selected = result.get("selected") or {}
            if result.get("status") == "city" and len(result.get("candidates") or []) > 1:
                return None
            if selected.get("station_code") and result.get("status") in {"city", "station"}:
                return (
                    selected.get("station_name") or raw,
                    selected.get("city") or "",
                    selected.get("station_code") or "",
                    selected.get("country") or "",
                )
            return None

        from agenda.travel import resolve_station
        station, city, code = resolve_station(raw)
        if code:
            resolved = resolve_station_query(code, station_type="train")
            country = ((resolved.get("selected") or {}).get("country")) or None
            return station, city, code, country
    except Exception:
        logger.exception("行程语音站点解析失败: mode=%s raw=%s", mode, raw)
    return None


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

        # ── 站名/机场统一解析（城市名 → 默认站；具体站保留代码）──
        mode = _trip_mode_from_text(raw_text)
        from_city = to_city = from_country = to_country = None
        from_code = to_code = None
        resolved_from = _resolve_trip_place(from_station_raw, mode)
        resolved_to = _resolve_trip_place(to_station_raw, mode)
        if resolved_from:
            from_station, from_city, from_code, from_country = resolved_from
        else:
            from_station = from_station_raw
        if resolved_to:
            to_station, to_city, to_code, to_country = resolved_to
        else:
            to_station = to_station_raw

        # LLM 的 from_city/to_city 作为 fallback
        if not from_city:
            from_city = t.get("from_city")
        if not to_city:
            to_city = t.get("to_city")

        # ── 缺失 from_station：火车默认 home_city；机场让用户补出发地 ──
        if not from_station and to_station and mode != "airport":
            from agenda.travel import DEFAULT_HOME_CITY
            resolved_home = _resolve_trip_place(DEFAULT_HOME_CITY, mode)
            if resolved_home:
                from_station, from_city, from_code, from_country = resolved_home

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
            "mode":         mode,
            "from_station": from_station,
            "to_station":   to_station,
            "from_code":    from_code,
            "to_code":      to_code,
            "from_city":    from_city,
            "to_city":      to_city,
            "from_country": from_country,
            "to_country":   to_country,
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
async def voice_asr(file: UploadFile = File(...), raw: bool = False):
    """
    纯语音识别（唤醒词检测专用）。
    与 /recognize 的区别：空文本也返回 status=ok（data.text=""），
    不触发前端全局错误提示，不跑 NLP 解析，供前端轮询唤醒使用。
    raw=1：听障实时字幕用，逐字转写（保留“嗯/好”等真实话语，不做方言词归一/指令过滤）。
    """
    started = time.perf_counter()
    audio_bytes = await file.read()
    _validate_multipart(audio_bytes, "/api/voice/asr")
    metric_kind = "caption_asr" if raw else "wake_asr"
    if raw and _caption_vad_rejected(audio_bytes):
        logger.info("ASR(caption) 未检测到人声（纯音乐/伴奏/噪声），跳过识别")
        record_voice_metric(metric_kind, success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _ok({"text": "", "confidence": 0.0, "vad_skipped": True})
    try:
        if raw:
            asr = await asyncio.to_thread(transcribe_caption, audio_bytes)
        else:
            asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"ASR({'caption' if raw else 'wake'}) 失败: {e}")
        record_voice_metric(metric_kind, success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _ok({"text": "", "confidence": 0.0}, "识别失败")

    text = (asr.text or "").strip()
    if not raw:
        text = _normalize_dialect_text(text)
    conf = float(getattr(asr, "confidence", 0.0) or 0.0)
    logger.info(f"ASR({'caption' if raw else 'wake'}) 识别: {text!r}  conf={conf:.2f}")
    record_voice_metric(metric_kind, success=bool(text),
                        latency_ms=(time.perf_counter() - started) * 1000)
    return _ok({"text": text, "confidence": conf})


@router.get("/asr/status")
def voice_asr_status():
    """查询 ASR 管道状态：在线通道/主后端/兜底，以及云通道熔断器状态。"""
    return _ok(get_asr_pipeline_status())


# ── Phase 5: 独立 Silero VAD 能力 ───────────────────────────────────

@router.get("/vad/status")
def voice_vad_status():
    """查询 Silero VAD 引擎状态（阈值/采样率/可用性，不触发推理）。"""
    from vad_service import get_vad_status
    return _ok(get_vad_status())


@router.post("/vad/analyze")
async def voice_vad_analyze(file: UploadFile = File(...)):
    """对上传音频做人声检测，返回人声段时间戳 + 占比。

    与 /asr 共用同一套 multipart 硬校验（空/超大/非法 magic 直接拒绝）。
    """
    audio_bytes = await file.read()
    _validate_multipart(audio_bytes, "/api/voice/vad/analyze")
    from vad_service import analyze_bytes
    try:
        result = await asyncio.to_thread(analyze_bytes, audio_bytes)
    except Exception as e:  # noqa: BLE001
        logger.error(f"VAD 分析失败: {e}")
        _fail("VAD 分析失败", 500)
    return _ok(result)


@router.post("/asr-partial")
async def voice_asr_partial(file: UploadFile = File(...), detect_stop: bool = False, captions: bool = False):
    """录音中途的部分识别：返回当前已识别文本，供前端检测「我说完了」等结束短语。

    - 优先本地 SenseVoice（准确、低延迟），不可用时回退 Vosk 小模型，不做 NLP、不触发全局错误提示；
    - detect_stop=1 时额外返回结束短语专用语法候选 stop_text/stop_confidence（Vosk 分支）；
      SenseVoice 分支由前端按自由文本末尾匹配结束短语；
    - 空文本 / 失败都返回 status=ok data.text=""，前端轮询时静默忽略；
    - 前端发 16kHz/16bit/单声道 WAV，_to_pcm 走内置 wave 直提，无需 ffmpeg。
    """
    audio_bytes = await file.read()
    _validate_multipart(audio_bytes, "/api/voice/asr-partial")
    if captions and _caption_vad_rejected(audio_bytes):
        logger.debug("asr-partial(captions) 未检测到人声，跳过")
        return _ok({"text": "", "stop_text": "", "stop_confidence": 0.0})
    try:
        if captions:
            text = await asyncio.to_thread(transcribe_caption_partial, audio_bytes)
            text = (text.text if hasattr(text, "text") else str(text or "")).strip()
            if text:
                logger.debug(f"asr-partial(captions): {text!r}")
            return _ok({"text": text, "stop_text": "", "stop_confidence": 0.0})
        from local_asr import recognize_partial
        result = await asyncio.to_thread(recognize_partial, audio_bytes, detect_stop)
    except Exception as e:
        logger.warning(f"asr-partial 失败: {e}")
        return _ok({"text": "", "stop_text": "", "stop_confidence": 0.0})
    if isinstance(result, dict):
        text = (result.get("text") or "").strip()
        stop_text = (result.get("stop_text") or "").strip()
        if text:
            logger.debug(f"asr-partial: {text!r}")
        if stop_text and stop_text != "[unk]":
            logger.info(
                f"asr-stop-grammar: {stop_text!r} "
                f"conf={float(result.get('stop_confidence') or 0):.2f}"
            )
        return _ok({
            "text": text,
            "stop_text": stop_text,
            "stop_confidence": result.get("stop_confidence", 0.0),
        })
    text = (result or "").strip()
    if text:
        logger.debug(f"asr-partial: {text!r}")
    return _ok({"text": text, "stop_text": "", "stop_confidence": 0.0})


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
    _validate_multipart(audio_bytes, "/api/voice/recognize")

    # ── 前端拦截：录音太短 / 全静音（解决 recognize 79% 快失败）──────
    # 16kHz 16bit 单声道 = 每秒 32000 bytes
    # < 0.3s = 用户没说话就提交；全 0 = NVDA 抢麦 / 被静音
    if len(audio_bytes) < 960:          # < 0.3s
        record_voice_metric("recognize", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail("没录到声音，请对着麦克风说（录音太短）")
    if not audio_bytes.strip(b'\x00'):  # 全 0
        record_voice_metric("recognize", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail("麦克风被静音或被其他程序占用，请检查录音设备")

    # ── Silero VAD 过滤：录音够长但全是噪声/静音 → 友好拒绝 ──
    # 复用 vad_service（faster-whisper 内置 ONNX，零新增依赖）
    from fastapi import HTTPException as _FastAPIEx
    try:
        from vad_service import analyze_bytes as _vad_analyze
        vad = await asyncio.to_thread(_vad_analyze, audio_bytes)
        logger.info(f"VAD check: available={vad.get('available')} rejected={vad.get('rejected')} ratio={vad.get('speech_ratio')}")
        if vad.get("available") and vad.get("rejected"):
            ratio = vad.get("speech_ratio", 0)
            record_voice_metric("recognize", success=False,
                                latency_ms=(time.perf_counter() - started) * 1000)
            logger.info(f"VAD 拒绝: audio_ms={vad.get('audio_ms')} speech_ms={vad.get('speech_ms')} ratio={ratio}")
            return _fail("没检测到你说话，请对着麦克风大声一点")
    except _FastAPIEx:
        raise  # _fail() 抛的 HTTPException 直接往上抛，别吞
    except Exception as _ve:  # noqa: BLE001 — VAD 挂了不影响主链路
        logger.warning(f"VAD 跳过: {type(_ve).__name__}: {_ve}")

    try:
        asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"ASR 失败: {e}")
        record_voice_metric("recognize", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail(f"语音识别失败：{e}")

    text = _normalize_dialect_text((asr.text or "").strip())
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

def _from_trip_result(pr: dict, raw_text: str = "", mode: str = "train") -> dict:
    """
    从 LLM/规则结果中提取扁平 trip 格式。
    与 _from_parse_result 不同：返回字段直接在顶层，无 intent/candidates/ambiguity。
    mode=airport 时按机场表解析，避免把机场名误当火车站。

    返回：{ action, mode, from_station, to_station, from_code, to_code,
             from_city, to_city, from_country, to_country,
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

    # ── 站名/机场统一解析；歧义或未知保留原文，由前端候选选择 ──
    from_station = from_city = from_country = None
    to_station   = to_city   = to_country   = None
    from_code = to_code = None

    if from_station_raw:
        resolved_from = _resolve_trip_place(from_station_raw, mode)
        if resolved_from:
            from_station, from_city, from_code, from_country = resolved_from
        else:
            from_station = from_station_raw
    if to_station_raw:
        resolved_to = _resolve_trip_place(to_station_raw, mode)
        if resolved_to:
            to_station, to_city, to_code, to_country = resolved_to
        else:
            to_station = to_station_raw

    # LLM 的 from_city/to_city 作为 fallback
    if not from_city:
        from_city = t.get("from_city")
    if not to_city:
        to_city = t.get("to_city")

    # ── 缺失 from_station：默认 home_city（机场模式不擅自补出发机场）──
    if not from_station and to_station and mode != "airport":
        from agenda.travel import DEFAULT_HOME_CITY
        resolved_home = _resolve_trip_place(DEFAULT_HOME_CITY, mode)
        if resolved_home:
            from_station, from_city, from_code, from_country = resolved_home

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
    vehicle_label = "机票" if mode == "airport" else "车票"
    if not to_station:
        action = "need_trip_info"
        from_label = from_city or from_station or "出发地"
        speech = f"想查去哪里的{vehicle_label}呢？请说一下目的地（当前出发地：{from_label}）"
    else:
        action = "plan_trip"
        from_label = from_city or from_station or "出发地"
        to_label   = to_city or to_station or "目的地"
        if len(dates) >= 2:
            d_label = f"{DateTimeHumanizer.date(dates[0], today)}至{DateTimeHumanizer.date(dates[-1], today)}共{len(dates)}天"
        else:
            d_label = DateTimeHumanizer.date(date_str, today)
        if mode == "airport":
            speech = f"正在查询{d_label}从{from_label}到{to_label}的航班"
        else:
            speech = f"正在查询{d_label}从{from_label}到{to_label}的车次，将自动添加到出行计划"

    return {
        "action":        action,
        "mode":          mode,
        "from_station":  from_station,
        "to_station":    to_station,
        "from_code":     from_code,
        "to_code":       to_code,
        "from_city":     from_city,
        "to_city":       to_city,
        "from_country":  from_country,
        "to_country":    to_country,
        "date":          date_str,
        "dates":         dates,
        "time":          time_str,
        "period":        period or "any",
        "speech":        speech,
        "method":        method,
    }


@router.post("/recognize-trip")
async def voice_recognize_trip(
    file: UploadFile = File(...),
    mode: str = Query("train", pattern="^(train|airport)$"),
):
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
    _validate_multipart(audio_bytes, "/api/voice/recognize-trip")
    try:
        asr = await asyncio.to_thread(recognize_audio, audio_bytes)
    except Exception as e:
        logger.error(f"Trip ASR 失败: {e}")
        record_voice_metric("trip", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail(f"语音识别失败：{e}")

    text = _normalize_dialect_text((asr.text or "").strip())
    logger.info(f"Trip ASR 识别: {text!r}  conf={asr.confidence:.2f}")

    if not text:
        record_voice_metric("trip", success=False,
                            latency_ms=(time.perf_counter() - started) * 1000)
        return _fail("未识别到内容，请重新录音")

    # ── Step 2：Trip-only LLM 解析（主路径）──
    result = None
    try:
        from nlp_parser import parse_trip_with_llm
        pr = await parse_trip_with_llm(text, mode=mode)
        result = _from_trip_result(pr, raw_text=text, mode=mode)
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
            mode=mode,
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
        "mode":          result.get("mode", mode),
        "from_station":  result.get("from_station"),
        "to_station":    result.get("to_station"),
        "from_code":     result.get("from_code"),
        "to_code":       result.get("to_code"),
        "from_city":     result.get("from_city"),
        "to_city":       result.get("to_city"),
        "from_country":  result.get("from_country"),
        "to_country":    result.get("to_country"),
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
            prefer_local=bool(body.prefer_local),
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
    owner: str | None = Field(default=None, pattern="^(main|pet)$")
    request_id: int | None = Field(default=None, ge=1, le=9_000_000_000_000_000)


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
            spoken = bool(nvda_try_speak(body.text, body.owner, body.request_id))
    except Exception as e:
        logger.warning(f"nvda-speak 失败: {e}")
    return _ok({"spoken": spoken, "nvda_available": available})


class NvdaCancelRequest(BaseModel):
    owner: str | None = Field(default=None, pattern="^(main|pet)$")
    request_id: int | None = Field(default=None, ge=1, le=9_000_000_000_000_000)
    release_only: bool = False


@router.post("/nvda-cancel")
def voice_nvda_cancel(body: NvdaCancelRequest | None = None):
    """跨窗口抢占/用户停止时打断 NVDA；不结束 NVDA，也不影响其它屏幕阅读器功能。"""
    cancelled = False
    try:
        if body and body.release_only and body.owner and body.request_id:
            cancelled = bool(nvda_release_speech(body.owner, body.request_id))
        else:
            cancelled = bool(nvda_cancel_speech(
                body.owner if body else None,
                body.request_id if body else None,
            ))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"nvda-cancel 失败（忽略）: {e}")
    return _ok({"cancelled": cancelled})


@router.get("/voices")
def voice_list():
    """获取可用音色列表。"""
    voice_list = [
        {"id": k, "name": v.split("（")[0], "description": v}
        for k, v in VOICES.items()
    ]
    return _ok(voice_list)


# ════════════════════════════════════════════════════════════════════
#  WebSocket 流式 ASR（init → bytes × N → finish）
# ════════════════════════════════════════════════════════════════════

async def _ws_send_json(ws: WebSocket, payload: dict) -> None:
    """统一的 JSON 帧发送（捕获发送异常，避免状态机崩）。"""
    try:
        await ws.send_text(json.dumps(payload, ensure_ascii=False))
    except Exception as e:
        logger.warning(f"ws-send 失败: {e}")
        raise


async def _ws_recv_frame(ws: WebSocket):
    """统一的帧接收 + 分流：返回 (kind, value)。
    kind in {"json", "bytes", "closed", "error"}
    """
    try:
        frame = await ws.receive()
    except WebSocketDisconnect:
        return ("closed", None)
    except Exception as e:
        logger.warning(f"ws-recv 异常: {e}")
        return ("error", str(e))

    # FastAPI / starlette 的 ws.receive() 返回 dict：
    #   {"type": "websocket_text"|"websocket_bytes"|"websocket_close"|...}
    ftype = frame.get("type", "")
    if ftype == "websocket_disconnect":
        return ("closed", None)
    if ftype == "websocket_close":
        return ("closed", None)
    if ftype == "websocket_bytes":
        return ("bytes", frame.get("bytes") or b"")
    if ftype == "websocket_text":
        try:
            return ("json", json.loads(frame.get("text") or "{}"))
        except json.JSONDecodeError:
            logger.warning("ws-recv: 文本帧不是合法 JSON，跳过")
            return ("json", {})
    # fallback：尝试 text/bytes 字段
    if "bytes" in frame:
        return ("bytes", frame["bytes"])
    if "text" in frame:
        try:
            return ("json", json.loads(frame["text"]))
        except Exception:
            return ("json", {})
    return ("error", f"unknown frame type: {ftype}")


@router.websocket("/ws-stream")
async def voice_ws_stream(websocket: WebSocket):
    """WebSocket 流式 ASR。支持 init / bytes / finish 三帧协议。

    协议（与前端 useRecorder.js 约定）：
      客户端 → {"type":"init"}
      后端  → {"type":"ready","backend":"torch_stream|exe_slide"}
      客户端 → 二进制音频块（16kHz / 16bit / 单声道 PCM）
      后端  → {"type":"partial","text":"...","is_final":false}
      客户端 → {"type":"finish"}
      后端  → {"type":"final","text":"...","duration_ms":N}
      后端  → 关闭
      （任一步后端可发）{"type":"error","msg":"..."}
    """
    await websocket.accept()
    session = None
    try:
        # ── 1. init 握手 ────────────────────────────────────────────
        kind, value = await _ws_recv_frame(websocket)
        if kind == "closed":
            return
        if kind == "error":
            await _ws_send_json(websocket, {"type": "error", "msg": f"recv error: {value}"})
            return
        if kind != "json" or (value or {}).get("type") != "init":
            await _ws_send_json(websocket, {"type": "error", "msg": "expected {type:init}"})
            return

        # ── 2. 建识别会话（层 1 → 层 2 自动回退）──────────────────────
        try:
            from funasr_streaming import new_session
            session = new_session(prefer_torch=True)
        except Exception as e:
            logger.error(f"ws-stream 会话创建失败: {e}")
            await _ws_send_json(websocket, {"type": "error", "msg": f"ASR init failed: {e}"})
            return

        await _ws_send_json(websocket, {
            "type": "ready",
            "backend": getattr(session, "backend", "unknown"),
        })

        # ── 3. 主循环：吃二进制 PCM 块 + finish 控制帧 ───────────────
        started_ns = time.time_ns()
        audio_frames = 0
        audio_bytes_total = 0

        while True:
            kind, value = await _ws_recv_frame(websocket)
            if kind == "closed":
                return   # 客户端断了，直接退出（session 在 finally 清理）
            if kind == "error":
                await _ws_send_json(websocket, {"type": "error", "msg": f"recv error: {value}"})
                return

            if kind == "bytes":
                if not value:
                    continue
                audio_frames += 1
                audio_bytes_total += len(value)

                # 把推理放到 to_thread 里跑，避免阻塞 event loop
                results = await asyncio.to_thread(session.push, value)
                for r in results:
                    await _ws_send_json(websocket, r)

            elif kind == "json":
                msg = value or {}
                mtype = msg.get("type")
                if mtype == "finish":
                    duration_ms = max(1, (time.time_ns() - started_ns) // 1_000_000)
                    results = await asyncio.to_thread(session.flush)
                    for r in results:
                        # flush 返回的 final 补 duration_ms
                        if r.get("type") == "final" and "duration_ms" not in r:
                            r = {**r, "duration_ms": duration_ms}
                        await _ws_send_json(websocket, r)
                    logger.info(
                        f"ws-stream done: backend={getattr(session, 'backend', '?')} "
                        f"frames={audio_frames} bytes={audio_bytes_total} duration_ms={duration_ms}"
                    )
                    return
                if mtype == "ping":
                    # 可选心跳：保持 websocket 不断（与推理解耦）
                    await _ws_send_json(websocket, {"type": "pong"})
                    continue
                # 未知 JSON type → 忽略，不终止
                logger.debug(f"ws-stream 忽略未知 JSON type={mtype}")

            # 其它 kind 也忽略

    except WebSocketDisconnect:
        logger.debug("ws-stream 客户端断开")
    except Exception as e:
        logger.exception(f"ws-stream 异常: {e}")
        try:
            await _ws_send_json(websocket, {"type": "error", "msg": str(e)[:200]})
        except Exception:
            pass
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass

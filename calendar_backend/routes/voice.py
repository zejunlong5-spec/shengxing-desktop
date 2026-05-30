"""
语音识别路由（Day3 统一管道版）。

一次 POST /api/voice/recognize 完成全链路：
    音频 → 阿里云 ISI → 中文文本
         → LLM 解析（nlp_parser）| 规则兜底（voice_command）
         → 模糊事件匹配（delete / update 时自动搜库）
         → 返回前端直接可用的结构化参数

前端只需一个接口、一次请求，按 action 字段展示不同 UI 即可。
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel, Field
from loguru import logger

from cloud_asr import recognize_audio
from crud import fuzzy_search_events
from voice_command import handle_command, humanize_date, humanize_time
from tts import synthesize, VOICES
from config import TTS_FORMAT

router = APIRouter(prefix="/api/voice", tags=["语音"])


# ── TTS 请求模型 ──────────────────────────────────────────────────
class SynthesizeRequest(BaseModel):
    text:  str = Field(..., min_length=1, max_length=1000, description="要合成的文本")
    voice: str = Field("longxiaochun", description="音色名称")
    rate:  float = Field(1.0, ge=0.5, le=2.0, description="语速")


# ── 统一响应包装（与 main.py 的 ok/fail 保持一致）────────────────
def _ok(data: dict, message: str = "成功") -> dict:
    return {"status": "ok", "message": message, "data": data}

def _fail(message: str, code: int = 400) -> dict:
    return {"status": "error", "message": message, "data": None}


# ── 从 LLM ParseResult 提取统一格式 ──────────────────────────────
def _from_parse_result(pr: dict) -> dict:
    """
    把 nlp_parser.parse_with_llm() 返回的 ParseResult 转成统一格式。
    delete / update 时额外做模糊事件匹配，填充 candidates 和 action。
    """
    intent    = pr.get("intent", "add")
    ambiguity = pr.get("ambiguity")
    method    = pr.get("method", "llm")

    params     = {}
    candidates = []
    action     = "prefill_create"
    speech     = ""
    today      = datetime.now()

    # ── add ──────────────────────────────────────────────────────
    if intent == "add":
        add = pr.get("add") or {}
        params = {
            "date":        add.get("date"),
            "time":        add.get("time"),
            "title":       add.get("title", ""),
            "description": add.get("description", ""),
        }
        action = "prefill_create"
        d_label = humanize_date(params["date"], today) if params["date"] else ""
        t_label = humanize_time(params["time"])         if params["time"] else ""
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
            speech = f"正在查询{humanize_date(params['start_date'], today)}的安排"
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

        if not date_str:
            action = "need_time"
            speech = "请说明要取消哪一天的安排"
        else:
            candidates = fuzzy_search_events(date_str, keyword, query_time=query_time)
            day_label  = humanize_date(date_str, today)
            if not candidates:
                action = "not_found"
                speech = f"{day_label}没有找到「{keyword}」的安排"
            elif len(candidates) == 1:
                ev     = candidates[0]
                action = "confirm_delete"
                speech = (f"要删除{day_label}"
                          f"{humanize_time(ev['event_time'])}的{ev['title']}吗？")
            else:
                action = "disambiguate_delete"
                speech = f"找到 {len(candidates)} 个匹配，请选择要删除哪一个"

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

        if not search_date:
            action = "need_time"
            speech = "请说明要修改哪一天的哪件事"
        else:
            candidates = fuzzy_search_events(search_date, keyword, query_time=query_time)
            day_label  = humanize_date(search_date, today)
            if not candidates:
                action = "not_found"
                speech = f"{day_label}没有找到「{keyword}」的安排"
            elif len(candidates) == 1:
                ev     = candidates[0]
                action = "confirm_update"
                nd_label = humanize_date(new_date, today) if new_date else ""
                nt_label = humanize_time(new_time)        if new_time else ""
                speech = (f"要把{ev['title']}从"
                          f"{humanize_date(ev['event_date'], today)}"
                          f"{humanize_time(ev['event_time'])}改到"
                          f"{nd_label}{nt_label}吗？")
            else:
                action = "disambiguate_update"
                speech = f"找到 {len(candidates)} 个匹配，请选择要修改哪一个"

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
    audio_bytes = await file.read()
    try:
        asr = recognize_audio(audio_bytes)
    except Exception as e:
        logger.error(f"ASR 失败: {e}")
        return _fail(f"语音识别失败：{e}")

    text = (asr.text or "").strip()
    logger.info(f"ASR 识别: {text!r}  conf={asr.confidence:.2f}")

    if not text:
        return _fail("未识别到内容，请重新录音")

    # ── Step 2：NLP 解析（LLM 主路径）────────────────────────────
    structured = None
    try:
        from nlp_parser import parse_with_llm
        pr = parse_with_llm(text)
        structured = _from_parse_result(pr)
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
    return _ok({
        "text":       text,
        "confidence": asr.confidence,
        **structured,
    }, message="识别成功")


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

    media_type = {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "pcm": "audio/l16;rate=22050",
    }.get(TTS_FORMAT, "audio/mpeg")

    return Response(
        content=audio_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": "inline",
            "X-TTS-Voice": body.voice,
        },
    )


@router.get("/voices")
def voice_list():
    """获取可用音色列表。"""
    voice_list = [
        {"id": k, "name": v.split("（")[0], "description": v}
        for k, v in VOICES.items()
    ]
    return _ok(voice_list)

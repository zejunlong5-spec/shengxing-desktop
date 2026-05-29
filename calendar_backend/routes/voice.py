from fastapi import APIRouter, UploadFile
from response import ok, fail
from voice import recognize
from nlp_parser import parse_with_llm
from intent import detect_intent, extract_title
from time_parser import parse_time
from schemas import VoiceParseRequest
from loguru import logger

router = APIRouter(prefix="/api/voice", tags=["语音交互"])


def _action(confidence: float, text: str) -> str:
    """将置信度映射为前端指令"""
    if not text:          return "manual_input"
    if confidence >= 0.65: return "proceed"
    if confidence >= 0.40: return "confirm_required"
    return "manual_input"


@router.post("/recognize")
async def voice_recognize(file: UploadFile):
    """
    音频 → 文字识别。

    响应字段：
      text          识别文本
      confidence    置信度 0–1
      model_used    使用的模型
      fallback_used 是否触发了降级
      warning       需展示给用户的提示（null 表示正常）
      action        proceed / confirm_required / manual_input
      intent        仅 action=proceed 时有值
    """
    result = await recognize(file)
    action = _action(result.confidence, result.text)
    intent = detect_intent(result.text) if action == "proceed" and result.text else None

    return ok({
        "text":          result.text,
        "confidence":    result.confidence,
        "model_used":    result.model_used,
        "fallback_used": result.fallback_used,
        "warning":       result.warning,
        "action":        action,
        "intent":        intent,
    })


@router.post("/parse")
def voice_parse(body: VoiceParseRequest):
    """
    文本 → 结构化意图。

    主路径：LLM 解析（覆盖所有自然语言场景）
    Fallback：正则意图 + dateparser 时间解析（离线兜底）

    前端拿到 ParseResult 后的处理：
      intent=add    → 弹预填确认表单 → POST /api/events
      intent=query  → 直接 GET /api/events?... 并展示
      intent=delete → 搜索匹配事件 → 让用户选择 → DELETE /api/events/{id}
      intent=update → 搜索原事件 + 展示新信息 → PUT /api/events/{id}
    """
    text = body.text

    # ── 主路径：LLM ──────────────────────────────────────────────
    try:
        result = parse_with_llm(text)

    except Exception as e:
        # ── Fallback：正则 + dateparser ───────────────────────────
        logger.warning(f"LLM 解析失败，降级到规则解析: {e}")
        intent              = detect_intent(text)
        date_str, time_str, _ = parse_time(text)
        title               = extract_title(text, intent)

        result = {
            "intent":     intent,
            "add":        {"date": date_str, "time": time_str,
                           "title": title, "description": ""} if intent == "add" else None,
            "query":      {"start_date": date_str, "end_date": None,
                           "keyword": None}                     if intent == "query" else None,
            "delete":     {"date": date_str, "keyword": title} if intent == "delete" else None,
            "update":     {"search_date": date_str, "keyword": title,
                           "new_date": None, "new_time": None,
                           "new_title": None}                   if intent == "update" else None,
            "confidence": 0.5,
            "ambiguity":  None,
            "method":     "fallback",
        }

    # ── 基础验证：add/delete/update 必须有时间信息 ───────────────
    if result.get("intent") in ("add", "delete", "update"):
        sub = result.get(result["intent"]) or {}
        has_date = sub.get("date") or sub.get("search_date")
        if not has_date:
            fail("无法识别时间，请说得更具体一些")

    return ok(result)

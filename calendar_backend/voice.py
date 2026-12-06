from dataclasses import dataclass
from typing import Optional
from loguru import logger
from fastapi import UploadFile

from voice_validator import validate_audio
from asr_service import recognize_audio, AsrResult


@dataclass
class RecognitionResult:
    text:          str
    confidence:    float
    model_used:    str
    fallback_used: bool
    warning:       Optional[str]


async def recognize(file: UploadFile) -> RecognitionResult:
    audio_bytes  = await file.read()
    content_type = file.content_type or ""
    filename     = file.filename or ""

    # ── 预校验（时长 / 静音检测）────────────────────────────────────
    val = validate_audio(audio_bytes, content_type, filename)
    if not val.valid:
        return RecognitionResult("", 0.0, "none", False, val.reason)

    # ── 阿里云 ISI 一句话识别 ────────────────────────────────────────
    try:
        result: AsrResult = recognize_audio(audio_bytes)
    except Exception as e:
        logger.error(f"阿里云 ISI 识别失败: {e}")
        return RecognitionResult("", 0.0, "ali_isi", True, f"语音识别失败: {e}")

    text = result.text
    conf = result.confidence

    warning = None
    if not text:
        warning = "未识别到语音内容，请重新录制"
    elif conf < 0.5:
        warning = f"识别置信度偏低（{conf:.0%}），请确认结果"

    logger.info(f"阿里云 ISI: '{text[:30]}' conf={conf:.2f}")

    return RecognitionResult(
        text=text,
        confidence=conf,
        model_used="ali_isi",
        fallback_used=False,
        warning=warning,
    )

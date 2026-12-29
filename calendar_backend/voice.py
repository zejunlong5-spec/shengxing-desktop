from dataclasses import dataclass
from typing import Optional
from loguru import logger
from fastapi import UploadFile

from voice_validator import validate_audio
from asr_service import recognize_audio

# AsrResult 定义在 cloud_asr 里，asr_service 只是在函数内部临时导入；
# 这里从真正的定义处取，避免 "cannot import name 'AsrResult'" 把整个模块带崩。
try:
    from cloud_asr import AsrResult
except Exception:  # noqa: BLE001  cloud_asr 依赖缺失时给个同构占位，识别主链路不靠它
    @dataclass
    class AsrResult:  # type: ignore[no-redef]
        text: str = ""
        confidence: float = 0.0
        raw_text: str = ""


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

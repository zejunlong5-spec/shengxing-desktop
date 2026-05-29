import os
import tempfile
import numpy as np
import whisper
from dataclasses import dataclass
from typing import Optional
from loguru import logger
from fastapi import UploadFile

from voice_validator import validate_audio, FORMAT_MAP

# 降级链：(模型尺寸, 最低可接受置信度)
# 满足阈值即返回，不继续向下；全部低于阈值则返回最佳结果
WHISPER_MODEL_CHAIN = [
    ("small", 0.65),
    ("base",  0.50),
    ("tiny",  0.0),     # 兜底，不设下限
]

_model_cache: dict = {}


def _load_model(size: str) -> whisper.Whisper:
    if size not in _model_cache:
        logger.info(f"加载 Whisper {size}（首次）")
        _model_cache[size] = whisper.load_model(size)
    return _model_cache[size]


def _calc_confidence(result: dict) -> float:
    """
    综合 avg_logprob（对数概率）和 no_speech_prob（无语音概率）
    得出 0–1 置信度。
    avg_logprob ∈ (-∞, 0]，映射到 [0,1]；no_speech 高时大幅降权。
    """
    segs = result.get("segments", [])
    if not segs:
        return 0.0
    avg_logprob = float(np.mean([s["avg_logprob"]    for s in segs]))
    no_speech   = float(np.mean([s["no_speech_prob"] for s in segs]))
    base     = float(np.clip(avg_logprob + 1.0, 0.0, 1.0))
    adjusted = base * (1.0 - no_speech)
    return round(adjusted, 3)


def _transcribe(audio_path: str, model_size: str) -> dict:
    return _load_model(model_size).transcribe(
        audio_path, language="zh", task="transcribe",
        fp16=False, verbose=False
    )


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

    # ── 预校验 ──────────────────────────────────────────────────
    val = validate_audio(audio_bytes, content_type)
    if not val.valid:
        return RecognitionResult("", 0.0, "none", False, val.reason)

    # ── 写临时文件 ───────────────────────────────────────────────
    suffix   = "." + FORMAT_MAP.get(content_type, "webm")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(audio_bytes)
            tmp_path = f.name

        best: Optional[RecognitionResult] = None

        for i, (model_size, min_conf) in enumerate(WHISPER_MODEL_CHAIN):
            try:
                raw  = _transcribe(tmp_path, model_size)
                conf = _calc_confidence(raw)
                text = raw["text"].strip()

                logger.info(f"Whisper {model_size}: '{text[:30]}' conf={conf}")

                if not text:
                    continue

                r = RecognitionResult(
                    text=text, confidence=conf,
                    model_used=model_size, fallback_used=(i > 0),
                    warning=None if conf >= 0.65
                            else f"识别置信度偏低（{conf:.0%}），请确认结果"
                )
                if conf >= min_conf:
                    return r                         # 达标，立即返回
                if best is None or conf > best.confidence:
                    best = r                         # 记录最佳

            except Exception as e:
                logger.error(f"Whisper {model_size} 异常: {e}")

        if best:
            logger.warning(f"全链置信度不足，返回最佳 conf={best.confidence}")
            return best

        return RecognitionResult("", 0.0, "none", True, "recognition_failed")

    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

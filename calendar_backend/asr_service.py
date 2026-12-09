"""语音识别统一入口：按配置选择 whisper / vosk / aliyun，主后端失败回退 vosk。"""

from loguru import logger

from config import ASR_BACKEND

BACKEND = ASR_BACKEND


def _load_backend(name: str):
    if name == "whisper":
        from whisper_asr import recognize_audio
        return recognize_audio
    if name == "aliyun":
        from cloud_asr import recognize_audio
        return recognize_audio
    from local_asr import recognize_audio
    return recognize_audio


_PRIMARY = _load_backend(ASR_BACKEND)
# 仅在主后端不是 vosk 时准备兜底，避免 aliyun/whisper 互相回退死循环
_FALLBACK = _load_backend("vosk") if ASR_BACKEND != "vosk" else None


def recognize_audio(audio_bytes: bytes):
    """主后端识别；失败时回退 vosk（仅一次），保证现场演示不中断。"""
    try:
        return _PRIMARY(audio_bytes)
    except Exception as e:
        if _FALLBACK is not None:
            logger.warning(f"{ASR_BACKEND} ASR 失败，回退 vosk: {e}")
            return _FALLBACK(audio_bytes)
        raise

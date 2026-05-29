import io
from dataclasses import dataclass
from typing import Optional
from pydub import AudioSegment
from pydub.silence import detect_silence
from loguru import logger

MIN_DURATION_MS  = 300
MAX_DURATION_MS  = 60_000
SILENCE_THRESH   = -50      # dBFS
MIN_NONSILENT_MS = 250

FORMAT_MAP = {
    "audio/webm":  "webm",
    "audio/ogg":   "ogg",
    "audio/wav":   "wav",
    "audio/mp4":   "mp4",
    "audio/m4a":   "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg":  "mp3",
    "audio/flac":  "flac",
}


@dataclass
class AudioValidation:
    valid:       bool
    reason:      Optional[str]       = None
    duration_ms: Optional[int]       = None
    audio_seg:   Optional[AudioSegment] = None   # 校验通过时返回，供调用方复用


def validate_audio(audio_bytes: bytes, content_type: str = "") -> AudioValidation:
    """
    三步预检：格式解析 → 时长 → 静音。

    在进入 Whisper 之前拦截无效音频，节省推理资源，
    同时给用户比"未识别到语音"更精确的错误提示。
    """
    # 1. 格式解析
    fmt = FORMAT_MAP.get(content_type, "webm")
    try:
        seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
    except Exception as e:
        logger.warning(f"音频格式解析失败 ({content_type}): {e}")
        return AudioValidation(False, reason="音频格式不支持，请重新录制")

    duration = len(seg)

    # 2. 时长校验
    if duration < MIN_DURATION_MS:
        return AudioValidation(False, f"录音太短（{duration}ms），请重新录制", duration)
    if duration > MAX_DURATION_MS:
        return AudioValidation(False, "录音超过 60 秒，请缩短后重试", duration)

    # 3. 静音检测
    silence_ranges = detect_silence(seg, min_silence_len=100, silence_thresh=SILENCE_THRESH)
    silent_ms      = sum(end - start for start, end in silence_ranges)
    nonsilent_ms   = duration - silent_ms

    if nonsilent_ms < MIN_NONSILENT_MS:
        return AudioValidation(False, "未检测到有效语音，请检查麦克风", duration)

    return AudioValidation(True, duration_ms=duration, audio_seg=seg)

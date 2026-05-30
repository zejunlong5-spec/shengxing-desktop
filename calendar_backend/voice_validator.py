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

_FORMAT_MAP = {
    "audio/webm":  "webm",
    "audio/ogg":   "ogg",
    "audio/wav":   "wav",
    "audio/mp4":   "mp4",
    "audio/m4a":   "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg":  "mp3",
    "audio/flac":  "flac",
}


def _resolve_format(content_type: str, filename: str = "") -> str:
    mime = content_type.split(";")[0].strip().lower() if content_type else ""
    fmt = _FORMAT_MAP.get(mime)
    if fmt:
        return fmt
    if filename:
        ext = filename.rsplit(".", 1)[-1].lower()
        for map_fmt in _FORMAT_MAP.values():
            if ext == map_fmt:
                return map_fmt
    return "webm"


@dataclass
class AudioValidation:
    valid:       bool
    reason:      Optional[str]        = None
    duration_ms: Optional[int]        = None
    audio_seg:   Optional[AudioSegment] = None


def validate_audio(
    audio_bytes: bytes,
    content_type: str = "",
    filename: str = "",
) -> AudioValidation:
    """
    三步预检：格式解析 → 时长 → 静音。

    ffmpeg 未安装时，pydub 抛 FileNotFoundError；此时跳过全部预检，
    直通 Whisper（Whisper 内置 ffmpeg-python / soundfile，自行解码）。
    其他解析异常同样放行，但以 WARNING 级别记录，便于排查。
    """
    fmt = _resolve_format(content_type, filename)

    # ── 1. 格式解析 ──────────────────────────────────────────────────────────
    try:
        seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)

    except FileNotFoundError:
        # ffmpeg 可执行文件不在 PATH —— 跳过预检，Whisper 自行解码
        logger.warning("ffmpeg 未找到，跳过音频预校验，直通 Whisper")
        return AudioValidation(valid=True, duration_ms=None, audio_seg=None)

    except Exception as e:
        # 其他解码失败（格式异常、文件截断等）—— 同样放行，
        # 让 Whisper 再试一次；若 Whisper 也失败，错误会在上层捕获。
        logger.warning(f"pydub 解析失败，跳过预校验直通 Whisper: {e}")
        return AudioValidation(valid=True, duration_ms=None, audio_seg=None)

    duration = len(seg)

    # ── 2. 时长校验 ──────────────────────────────────────────────────────────
    if duration < MIN_DURATION_MS:
        return AudioValidation(
            valid=False,
            reason=f"录音太短（{duration} ms），请重新录制",
            duration_ms=duration,
        )
    if duration > MAX_DURATION_MS:
        return AudioValidation(
            valid=False,
            reason="录音超过 60 秒，请缩短后重试",
            duration_ms=duration,
        )

    # ── 3. 静音检测 ──────────────────────────────────────────────────────────
    silence_ranges = detect_silence(seg, min_silence_len=100, silence_thresh=SILENCE_THRESH)
    silent_ms      = sum(end - start for start, end in silence_ranges)
    nonsilent_ms   = duration - silent_ms

    if nonsilent_ms < MIN_NONSILENT_MS:
        return AudioValidation(
            valid=False,
            reason="未检测到有效语音，请检查麦克风",
            duration_ms=duration,
        )

    return AudioValidation(valid=True, duration_ms=duration, audio_seg=seg)
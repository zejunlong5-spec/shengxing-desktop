"""Phase 5: 独立 Silero VAD 服务模块。

此前 Silero VAD 只藏在 whisper_asr._trim_by_vad 里（ASR 预检内部），
外部（前端、诊断脚本、功能验证师）无法单独调用。本模块把 Silero VAD
抽成独立能力：

- analyze_audio(audio: np.ndarray) → 人声段检测（毫秒级时间戳 + 占比）
- analyze_bytes(audio_bytes)        → WAV/常见音频字节 → 同一结果
- get_vad_status()                  → 引擎/阈值/可用性（不加载模型）

实现复用 faster-whisper 内置的 Silero ONNX 模型（venv 已装，零新增依赖），
不引入 torch / 独立 silero-vad 包。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import numpy as np
from loguru import logger

from cloud_asr import _to_pcm

SAMPLE_RATE = 16000

# 与 whisper_asr 预检保持一致的默认阈值，可用 VAD_* 环境变量覆盖。
_VAD_THRESHOLD = float(os.getenv("VAD_THRESHOLD", "0.6"))
_VAD_MIN_SPEECH_MS = int(os.getenv("VAD_MIN_SPEECH_MS", "250"))
_VAD_MIN_SILENCE_MS = int(os.getenv("VAD_MIN_SILENCE_MS", "500"))
_VAD_PAD_MS = int(os.getenv("VAD_PAD_MS", "300"))
# 短于此长度（秒）不做「无人声直接拒绝」，防止极短指令被误杀。
_MIN_REJECT_AUDIO_S = float(os.getenv("VAD_MIN_AUDIO_S", "0.8"))


def _load_get_timestamps():
    """延迟导入 faster-whisper 内置的 Silero VAD（导入失败返回 None）。"""
    try:
        from faster_whisper.vad import get_speech_timestamps
        return get_speech_timestamps
    except Exception as e:  # noqa: BLE001 — 依赖缺失时降级为不可用
        logger.warning(f"Silero VAD 不可用: {e}")
        return None


def get_vad_status() -> Dict[str, Any]:
    """查询 VAD 引擎状态（不触发模型推理，毫秒级返回）。"""
    fn = _load_get_timestamps()
    return {
        "available": fn is not None,
        "engine": "silero-onnx (faster-whisper)" if fn else "unavailable",
        "sample_rate": SAMPLE_RATE,
        "threshold": _VAD_THRESHOLD,
        "min_speech_ms": _VAD_MIN_SPEECH_MS,
        "min_silence_ms": _VAD_MIN_SILENCE_MS,
        "pad_ms": _VAD_PAD_MS,
        "min_reject_audio_s": _MIN_REJECT_AUDIO_S,
    }


def analyze_audio(audio: np.ndarray, *,
                  threshold: Optional[float] = None,
                  min_speech_ms: Optional[int] = None,
                  min_silence_ms: Optional[int] = None,
                  pad_ms: Optional[int] = None) -> Dict[str, Any]:
    """对 16kHz float32 单声道音频做人声检测。

    Returns:
        {
          available: bool,          # VAD 引擎是否可用
          detected: bool | None,    # 是否检测到人声（None=引擎不可用/出错）
          audio_ms: int,
          speech_ms: int,
          speech_ratio: float,      # speech_ms / audio_ms
          segments: [{start_ms, end_ms}],
          rejected: bool,           # 按 min_reject_audio_s 规则是否判定「无人声」
          error: str | None,
        }
    """
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    audio_ms = int(audio.size / SAMPLE_RATE * 1000)
    base = {
        "available": False,
        "detected": None,
        "audio_ms": audio_ms,
        "speech_ms": 0,
        "speech_ratio": 0.0,
        "segments": [],
        "rejected": False,
        "error": None,
    }

    if audio.size == 0:
        base["error"] = "空音频"
        return base

    fn = _load_get_timestamps()
    if fn is None:
        base["error"] = "Silero VAD 不可用"
        return base

    try:
        timestamps = fn(
            audio,
            sampling_rate=SAMPLE_RATE,
            threshold=_VAD_THRESHOLD if threshold is None else float(threshold),
            min_speech_duration_ms=_VAD_MIN_SPEECH_MS if min_speech_ms is None else int(min_speech_ms),
            min_silence_duration_ms=_VAD_MIN_SILENCE_MS if min_silence_ms is None else int(min_silence_ms),
            speech_pad_ms=_VAD_PAD_MS if pad_ms is None else int(pad_ms),
        )
    except Exception as e:  # noqa: BLE001 — 原生推理异常不能穿透到路由层
        logger.warning(f"Silero VAD 分析失败: {e}")
        base["error"] = f"{type(e).__name__}: {e}"
        return base

    segments: List[Dict[str, int]] = [
        {
            "start_ms": int(round(t["start"] / SAMPLE_RATE * 1000)),
            "end_ms": int(round(t["end"] / SAMPLE_RATE * 1000)),
        }
        for t in timestamps
    ]
    speech_samples = sum(max(0, t["end"] - t["start"]) for t in timestamps)
    speech_ms = int(round(speech_samples / SAMPLE_RATE * 1000))
    detected = bool(timestamps)

    base.update({
        "available": True,
        "detected": detected,
        "speech_ms": speech_ms,
        "speech_ratio": round(speech_ms / audio_ms, 3) if audio_ms else 0.0,
        "segments": segments,
        # 与 whisper_asr 预检同一规则：短音频不因无人声直接拒绝
        "rejected": (not detected) and (audio.size / SAMPLE_RATE >= _MIN_REJECT_AUDIO_S),
    })
    return base


def analyze_bytes(audio_bytes: bytes, **kwargs: Any) -> Dict[str, Any]:
    """音频字节（WAV/OGG/MP3 等）→ PCM → VAD 分析；kwargs 透传给 analyze_audio。"""
    if not audio_bytes:
        return analyze_audio(np.zeros(0, dtype=np.float32))
    try:
        pcm = _to_pcm(audio_bytes)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"VAD 音频解码失败: {e}")
        return {
            "available": True, "detected": None, "audio_ms": 0,
            "speech_ms": 0, "speech_ratio": 0.0, "segments": [],
            "rejected": False, "error": f"音频解码失败: {type(e).__name__}: {e}",
        }
    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return analyze_audio(audio, **kwargs)

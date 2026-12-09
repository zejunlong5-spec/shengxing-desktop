"""faster-whisper 本地高精度语音识别后端。

接口与 local_asr.recognize_audio 完全一致：audio_bytes -> AsrResult。
- 输入前端 WAV（16kHz/16bit/单声道），经 _to_pcm 提取 PCM；
- 转 numpy float32 直接推理，绕过 PyAV（规避 av 19 的 metadata_errors 兼容问题）；
- 输出繁体时自动转简体（zhconv），下游 LLM/规则解析不受影响；
- 模型优先读本地打包目录（离线），不存在则回退 HF 自动下载/缓存（dev）。
"""

import os
import threading

import numpy as np
from loguru import logger

from cloud_asr import AsrResult, _to_pcm
from config import (
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_LANGUAGE,
    WHISPER_MODEL_PATH,
)
# 注意：whisper 不接 webrtc_clean_pcm 预处理——WebRTC 降噪会轻微削波，
# 反而拖累对前端敏感的 whisper；whisper 自带稳健特征提取，直接喂原始 PCM。
# webrtc 预处理仅用于较弱的 vosk 后端（见 local_asr.py）。

_MODEL = None
_LOAD_LOCK = threading.Lock()


def _get_model():
    """懒加载 faster-whisper 模型（进程内单例，首次识别时加载）。"""
    global _MODEL
    if _MODEL is None:
        with _LOAD_LOCK:
            if _MODEL is None:
                from faster_whisper import WhisperModel
                # 本地打包模型存在 → 离线直读；否则用模型名让 HF 下载/缓存（dev）
                model_ref = WHISPER_MODEL_PATH if os.path.isdir(WHISPER_MODEL_PATH) else "small"
                logger.info(
                    f"加载 faster-whisper 模型: {model_ref} "
                    f"({WHISPER_DEVICE}/{WHISPER_COMPUTE_TYPE})"
                )
                _MODEL = WhisperModel(
                    model_ref, device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE_TYPE
                )
                logger.info("faster-whisper 模型加载完成")
    return _MODEL


def _to_simplified(text: str) -> str:
    """繁体转简体；失败原样返回。"""
    if not text:
        return text
    try:
        from zhconv import convert
        return convert(text, "zh-cn")
    except Exception:
        return text


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """本地 whisper 识别：音频字节 → 文本。"""
    model = _get_model()
    pcm = _to_pcm(audio_bytes)
    logger.info(
        f"ASR(whisper) 诊断: audio={len(audio_bytes)}B pcm={len(pcm)}B"
    )

    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    segs, info = model.transcribe(
        audio,
        language=WHISPER_LANGUAGE,
        beam_size=5,
        vad_filter=True,                  # 裁掉首尾静音
        condition_on_previous_text=False, # 短句不串台、减少幻觉
    )
    text = "".join(s.text for s in segs).strip()
    text = _to_simplified(text)

    # whisper 不输出逐字置信度，用语言概率近似；有文本即视为高置信
    lang_prob = float(getattr(info, "language_probability", 0.0) or 0.0)
    confidence = max(lang_prob, 0.9) if text else 0.0

    logger.info(f"faster-whisper 识别结果：{text!r}  lang_prob={lang_prob:.2f}")
    return AsrResult(text=text, confidence=confidence, raw_text=text)

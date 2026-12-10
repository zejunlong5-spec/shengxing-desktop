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
    MODELS_DIR,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_HOTWORDS,
    WHISPER_INITIAL_PROMPT,
    WHISPER_LANGUAGE,
    WHISPER_MODEL_PATH,
)
# 注意：whisper 不接 webrtc_clean_pcm 预处理——WebRTC 降噪会轻微削波，
# 反而拖累对前端敏感的 whisper；whisper 自带稳健特征提取，直接喂原始 PCM。
# webrtc 预处理仅用于较弱的 vosk 后端（见 local_asr.py）。

# 内置默认热词表：常见城市 + 日程/出行高频词。
# 精简在 ~150 token 以内（超过会让 whisper 忽略提示），按场景可在 .env 用 WHISPER_HOTWORDS 覆盖。
# 注意：不含唤醒词「小伴」——唤醒词由前端 KWS 消费，若放进热词/前缀会偏置模型，
# 导致「小伴」碎片漏进指令识别结果（用户反馈的「小伴 小伴小伴」即与此有关）。
_DEFAULT_HOTWORDS = (
    "北京 上海 广州 深圳 杭州 武汉 成都 重庆 西安 南京 天津 苏州 "
    "提醒 日程 会议 闹钟 明天 今天 后天 早上 下午 晚上 上午 中午 "
    "火车 高铁 机票 航班 订票 导航 天气"
)
# 解码前缀提示：种子一段领域风格文本，引导用词与标点（如「北京」不写成「武汉」）。
_DEFAULT_INITIAL_PROMPT = "提醒我明天上午十点去北京开会。今天北京天气怎么样？"

_MODEL = None
_LOAD_LOCK = threading.Lock()


def _resolve_model_ref() -> str:
    """选最优可用的本地模型：medium（更准）优先，其次配置的 small。

    必须目录内存在 model.bin 才算完整（避免下载中途切换导致加载失败 →
    回退到会崩溃的大 vosk）。都不完整时返回 "small"，让 faster-whisper 走 HF 下载/缓存。
    """
    medium = os.path.join(MODELS_DIR, "faster-whisper-medium")
    for cand in (medium, WHISPER_MODEL_PATH):
        if cand and os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "model.bin")):
            return cand
    return "small"


def _get_model():
    """懒加载 faster-whisper 模型（进程内单例，首次识别时加载）。"""
    global _MODEL
    if _MODEL is None:
        with _LOAD_LOCK:
            if _MODEL is None:
                from faster_whisper import WhisperModel
                model_ref = _resolve_model_ref()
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
    # 热词偏置 + 前缀提示：减少专名误听（小伴→小半、北京→武汉）。
    # 留空（WHISPER_HOTWORDS=""）时用内置领域词表，避免每次都传重复内容。
    hotwords = WHISPER_HOTWORDS.strip() or _DEFAULT_HOTWORDS
    initial_prompt = WHISPER_INITIAL_PROMPT.strip() or _DEFAULT_INITIAL_PROMPT
    segs, info = model.transcribe(
        audio,
        language=WHISPER_LANGUAGE,
        beam_size=5,
        vad_filter=True,                  # 裁掉首尾静音
        condition_on_previous_text=False, # 短句不串台、减少幻觉
        initial_prompt=initial_prompt,    # 解码前缀：引导领域用词/标点
        hotwords=hotwords,                # 领域词加权，beam search 偏向这些词
    )
    segs = list(segs)   # 物化生成器，既要取文本也要取 avg_logprob
    text = "".join(s.text for s in segs).strip()
    text = _to_simplified(text)

    # 真实置信度：由分段 avg_logprob 推导（exp → 0~1）。
    # 比「有文本就算 0.9」更能反映识别质量，低置信时前端可反问确认。
    if segs and text:
        avg_logprob = sum(float(s.avg_logprob) for s in segs) / len(segs)
        confidence = float(np.clip(np.exp(avg_logprob), 0.0, 1.0))
    else:
        confidence = 0.0
    lang_prob = float(getattr(info, "language_probability", 0.0) or 0.0)

    logger.info(
        f"faster-whisper 识别结果：{text!r}  confidence={confidence:.2f}  "
        f"lang_prob={lang_prob:.2f}"
    )
    return AsrResult(text=text, confidence=confidence, raw_text=text)

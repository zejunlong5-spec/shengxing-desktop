"""WebRTC 音频前端预处理：降噪(NS) + 自动增益(AGC) + 高通滤波。

在 ASR 前清洗 16kHz/16bit/单声道 PCM，提升嘈杂/导航环境的识别率。
- AEC（回声消除）需要「播放参考信号」，当前前端上传不带，故关闭；
  仅开 NS + AGC + 高通，对现有上传链路零改动即可生效。
- 处理失败时原样返回，绝不阻断 ASR。
- 可通过环境变量 AUDIO_PREPROCESS=0 全局关闭。
"""

import os
import threading

import numpy as np
from loguru import logger

ENABLED = os.getenv("AUDIO_PREPROCESS", "1") == "1"

_PROCESSOR = None
_LOCK = threading.Lock()
_INIT_LOCK = threading.Lock()

# WebRTC 标准帧长：16kHz 下 10ms = 160 样本
_FRAME = 160


def _get_processor():
    """懒加载 AudioProcessor（进程内单例）。"""
    global _PROCESSOR
    if _PROCESSOR is None:
        with _INIT_LOCK:
            if _PROCESSOR is None:
                from pywebrtc_audio import AudioProcessor
                _PROCESSOR = AudioProcessor(
                    sample_rate=16000,
                    noise_suppression=True,
                    auto_gain_control=True,
                    echo_cancellation=False,   # 无播放参考，不开 AEC
                    stream_delay_ms=0,
                )
    return _PROCESSOR


def webrtc_clean_pcm(pcm: bytes) -> bytes:
    """清洗 16kHz/16bit/单声道小端 PCM，返回同格式 PCM。

    任何异常都吞掉并返回原始 pcm，保证 ASR 不被预处理拖垮。
    """
    if not ENABLED or not pcm:
        return pcm
    try:
        proc = _get_processor()
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        n = len(samples)
        if n < _FRAME:
            return pcm  # 太短不值得处理

        out_chunks = []
        # NS/AGC 是有状态的：每次识别前 reset，避免跨请求残留；
        # 整段加锁，防止并发识别互相污染滤波器状态。
        with _LOCK:
            proc.reset()
            for i in range(0, n - _FRAME + 1, _FRAME):
                cleaned = proc.process(samples[i:i + _FRAME])
                out_chunks.append(np.asarray(cleaned, dtype=np.float32))
            # 尾部不足一帧的原样保留
            tail = n % _FRAME
            if tail:
                out_chunks.append(samples[n - tail:])

        if not out_chunks:
            return pcm
        merged = np.clip(np.concatenate(out_chunks), -1.0, 1.0)
        return (merged * 32767).astype(np.int16).tobytes()
    except Exception as e:
        logger.warning(f"WebRTC 预处理失败，跳过（不影响 ASR）: {e}")
        return pcm

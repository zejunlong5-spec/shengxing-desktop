"""本地离线语音识别（Vosk）。

特点：
- 完全离线，不需要云服务与网络，适合现场演示；
- 首次识别时加载模型（约 1~2 秒），之后常驻内存；
- 输入为前端上传的音频字节，自动转为 16kHz 16bit 单声道 PCM。

模型目录默认：calendar_backend/models/vosk-model-small-cn-0.22
可通过环境变量 VOSK_MODEL_PATH 指定。
"""

import json
import os
import threading

from loguru import logger

from config import VOSK_MODEL_PATH
from cloud_asr import AsrResult, _to_pcm

_MODEL = None
_MODEL_LOCK = threading.Lock()
_RECOG_LOCK = threading.Lock()   # Vosk 模型不支持并发识别，串行化保证稳定


def _get_model():
    """懒加载 Vosk 模型（进程内单例）。"""
    global _MODEL
    if _MODEL is None:
        with _MODEL_LOCK:
            if _MODEL is None:
                from vosk import Model, SetLogLevel

                if not os.path.isdir(VOSK_MODEL_PATH):
                    raise RuntimeError(
                        f"本地语音模型不存在：{VOSK_MODEL_PATH}，"
                        "请将 vosk-model-small-cn-0.22 放到 calendar_backend/models/ 下"
                    )
                SetLogLevel(-1)          # 关闭 Vosk 的调试日志
                logger.info(f"加载本地语音模型：{VOSK_MODEL_PATH}")
                _MODEL = Model(VOSK_MODEL_PATH)
                logger.info("本地语音模型加载完成")
    return _MODEL


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """本地离线识别：音频字节 → 文本。"""
    from vosk import KaldiRecognizer

    model = _get_model()
    pcm = _to_pcm(audio_bytes)

    with _RECOG_LOCK:
        rec = KaldiRecognizer(model, 16000)
        rec.SetWords(True)
        chunk_size = 8000
        for i in range(0, len(pcm), chunk_size):
            rec.AcceptWaveform(pcm[i: i + chunk_size])
        result = json.loads(rec.FinalResult() or "{}")

    # 中文模型输出词之间带空格，处理成连续文本
    text = "".join((result.get("text") or "").split())
    words = result.get("result") or []
    if words:
        confidence = round(sum(w.get("conf", 0.0) for w in words) / len(words), 3)
    else:
        confidence = 1.0 if text else 0.0

    logger.info(f"本地语音识别结果：{text!r}  conf={confidence:.2f}")
    return AsrResult(text=text, confidence=confidence, raw_text=text)

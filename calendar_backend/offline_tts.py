"""sherpa-onnx 离线神经语音合成（本地 VITS 中文模型，断网也能自然朗读）。

接入点：tts.synthesize() 在 edge-tts / DashScope 都失败后、Windows SAPI 兜底之前调用。
- 运行时依赖 sherpa_onnx（打包运行时已带，28MB）与随包模型 models/vits-zh-hf-fanchen-C
- 模型缺失 / 导入失败 / 合成异常都返回 None，调用方继续走 SAPI，不影响任何既有链路
- 只处理较短文本（MAX_OFFLINE_TTS_CHARS 以内）；长文本合成耗时不可控，直接交给 SAPI

模型来源：https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models
（vits-zh-hf-fanchen-C.tar.bz2，随包 models/vits-zh-hf-fanchen-C/SOURCE.txt 记录出处）
"""
from __future__ import annotations

import io
import threading
import wave
from pathlib import Path
from typing import Optional

from loguru import logger

MODEL_DIR = Path(__file__).resolve().parent / "models" / "vits-zh-hf-fanchen-C"
MODEL_FILE = MODEL_DIR / "vits-zh-hf-fanchen-C.onnx"
LEXICON_FILE = MODEL_DIR / "lexicon.txt"
TOKENS_FILE = MODEL_DIR / "tokens.txt"
DICT_DIR = MODEL_DIR / "dict"
_RULE_FSTS = ("phone.fst", "date.fst", "number.fst")

# 只接管短文本：实测（2 线程 CPU）21 字 1.6s、68 字 4.9s；再长会拖慢兜底响应，
# 超过这个长度直接交给 SAPI（0.7 秒出声，音色机械但快）。
MAX_OFFLINE_TTS_CHARS = 80
NUM_THREADS = 2

_lock = threading.Lock()
_tts = None
_init_failed = False


def model_files_ok() -> bool:
    """三个必需模型文件在不在（纯文件检查，不加载模型）。"""
    return MODEL_FILE.is_file() and LEXICON_FILE.is_file() and TOKENS_FILE.is_file()


def available() -> bool:
    """离线 TTS 是否可用（模型文件齐全且 sherpa_onnx 能导入）。"""
    if not model_files_ok():
        return False
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _rule_fsts() -> str:
    return ",".join(str(MODEL_DIR / n) for n in _RULE_FSTS if (MODEL_DIR / n).is_file())


def _load_tts():
    """惰性加载模型（首次合成时）；失败只记一次，后续直接跳过。"""
    global _tts, _init_failed
    with _lock:
        if _tts is not None:
            return _tts
        if _init_failed or not model_files_ok():
            return None
        try:
            import sherpa_onnx

            vits = sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(MODEL_FILE),
                lexicon=str(LEXICON_FILE),
                tokens=str(TOKENS_FILE),
                dict_dir=str(DICT_DIR) if DICT_DIR.is_dir() else "",
            )
            model = sherpa_onnx.OfflineTtsModelConfig(
                vits=vits, num_threads=NUM_THREADS, provider="cpu", debug=False
            )
            cfg = sherpa_onnx.OfflineTtsConfig(
                model=model, rule_fsts=_rule_fsts(), max_num_sentences=1
            )
            _tts = sherpa_onnx.OfflineTts(cfg)
            logger.info("sherpa-onnx 离线 TTS 模型加载成功")
            return _tts
        except Exception as e:  # noqa: BLE001
            _init_failed = True
            logger.warning(f"sherpa-onnx 离线 TTS 初始化失败（后续不再尝试）: {e}")
            return None


def _pcm_to_wav(samples, sample_rate: int) -> bytes:
    """float32 采样 → 单声道 16bit PCM WAV 字节。"""
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    arr = np.clip(arr, -1.0, 1.0)
    pcm = (arr * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sample_rate))
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def synthesize_wav(text: str, rate: float = 1.0, sid: int = 0) -> Optional[bytes]:
    """合成一段 WAV；任何失败（缺模型/太长/异常）都返回 None，由调用方回退 SAPI。"""
    t = (text or "").strip()
    if not t:
        return None
    if len(t) > MAX_OFFLINE_TTS_CHARS:
        logger.debug(f"sherpa-onnx 离线 TTS 跳过长文本（{len(t)} 字 > {MAX_OFFLINE_TTS_CHARS}）")
        return None
    tts = _load_tts()
    if tts is None:
        return None
    try:
        speed = float(rate)
        if not (0.5 <= speed <= 2.0):
            speed = 1.0
        audio = tts.generate(t, sid=int(sid), speed=speed)
        samples = getattr(audio, "samples", None)
        sr = int(getattr(audio, "sample_rate", 0) or 0)
        if samples is None or sr <= 0 or len(samples) == 0:
            return None
        return _pcm_to_wav(samples, sr)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"sherpa-onnx 离线 TTS 合成失败: {e}")
        return None
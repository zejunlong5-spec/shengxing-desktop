"""Phase 7: TTS 模块 — edge-tts (联网免费, 默认).

edge-tts: 微软在线 TTS，8 种精选中文语音，免费，需联网
API: synthesize(text, voice, rate) -> bytes (WAV)
"""
from __future__ import annotations
import os, tempfile, threading
from typing import Optional

from loguru import logger

# 常用 edge-tts 中文语音
EDGE_VOICES = [
    {"id": "zh-CN-XiaoxiaoNeural",  "name": "晓晓", "gender": "女", "desc": "温柔女声（推荐）"},
    {"id": "zh-CN-XiaoyiNeural",   "name": "晓伊", "gender": "女", "desc": "活泼女声"},
    {"id": "zh-CN-YunxiNeural",    "name": "云希", "gender": "男", "desc": "磁性男声（推荐）"},
    {"id": "zh-CN-YunjianNeural",  "name": "云健", "gender": "男", "desc": "青年男声"},
    {"id": "zh-CN-XiaohanNeural",  "name": "晓涵", "gender": "女", "desc": "成熟女声"},
    {"id": "zh-CN-YunyangNeural",  "name": "云扬", "gender": "男", "desc": "沉稳男声"},
]

_lock = threading.Lock()
_edge_ok = False
_edge_error = None


def _probe() -> None:
    global _edge_ok, _edge_error
    try:
        import edge_tts  # noqa
        _edge_ok = True
    except ImportError:
        _edge_error = "edge-tts 未安装: pip install edge-tts"


def synthesize(text: str, voice: str = "zh-CN-XiaoxiaoNeural",
               rate: str = "+0%", volume: str = "+0%") -> Optional[bytes]:
    """合成 WAV 音频 bytes。

    Args:
        text:   中文文本
        voice:  edge-tts voice name
        rate:   语速偏移 "+10%" / "-20%"
        volume: 音量偏移
    Returns: WAV bytes, 失败 None
    """
    _probe()
    if not _edge_ok:
        logger.error(f"TTS 不可用: {_edge_error}")
        return None
    if not text or not text.strip():
        return None

    try:
        import edge_tts
        communicate = edge_tts.Communicate(text.strip(), voice, rate=rate, volume=volume)

        # save_sync 到临时文件再读（新版 edge-tts stream 返回 dict 不兼容）
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name

        with _lock:
            communicate.save_sync(tmp_path)

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 44:
            with open(tmp_path, "rb") as f:
                wav = f.read()
            os.unlink(tmp_path)
            return wav
        else:
            os.unlink(tmp_path)
            logger.error("TTS save_sync 写入文件为空")
            return None
    except Exception as e:
        logger.error(f"edge-tts synthesize FAILED: {e}")
        return None


def tts_status() -> dict:
    _probe()
    return {
        "available": _edge_ok,
        "error": _edge_error if not _edge_ok else None,
        "engine": "edge-tts (微软免费在线 TTS)",
        "network_required": True,
        "voices": EDGE_VOICES,
        "note": "首次合成需要联网，约 1-2 秒返回",
    }

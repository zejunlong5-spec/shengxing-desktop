"""
DashScope TTS 语音合成模块。

将文本转换为语音，返回音频字节供前端播放。
支持 qwen3-tts-flash / cosyvoice-v3-flash 等模型。
"""

from typing import Optional
from loguru import logger
import httpx

from config import DASHSCOPE_API_KEY, TTS_MODEL, TTS_VOICE, TTS_FORMAT

DASHSCOPE_TTS_URL = "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/speech"

# ── 音色列表（中文为主）────────────────────────────────────────────
VOICES = {
    "longxiaochun": "龙小春（女声·通用）",
    "longxiaoxia":  "龙小夏（女声·温柔）",
    "longyuxuan":   "龙雨轩（女声·活泼）",
    "longlaotie":   "龙老铁（男声·沉稳）",
    "longbobo":     "龙波波（男声·亲切）",
}


def synthesize(
    text: str,
    voice: str = TTS_VOICE,
    model: str = TTS_MODEL,
    fmt: str = TTS_FORMAT,
    rate: float = 1.0,
    volume: int = 50,
) -> bytes:
    """
    调用 DashScope TTS 将文本转为语音音频。

    Args:
        text:   要合成的文本（最长 1000 字符）
        voice:  音色名称，默认 longxiaochun
        model:  TTS 模型名
        fmt:    音频格式 (mp3 / wav / pcm)
        rate:   语速 0.5–2.0，默认 1.0
        volume: 音量 0–100，默认 50

    Returns:
        音频字节数据

    Raises:
        RuntimeError: API 调用失败或返回错误
    """
    if not text or not text.strip():
        raise ValueError("合成文本不能为空")

    text = text.strip()[:1000]  # 限制长度

    payload = {
        "model": model,
        "input": {
            "text": text,
        },
        "parameters": {
            "voice":      voice,
            "format":     fmt,
            "sample_rate": 22050,
            "rate":       rate,
            "volume":     volume,
        },
    }

    headers = {
        "Authorization": f"Bearer {DASHSCOPE_API_KEY}",
        "Content-Type":  "application/json",
    }

    logger.info(f"TTS 合成: model={model} voice={voice} text='{text[:40]}...'")

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(DASHSCOPE_TTS_URL, json=payload, headers=headers)

        # 成功：返回音频二进制
        if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("audio/"):
            logger.info(f"TTS 成功: {len(resp.content)} bytes")
            return resp.content

        # 失败：尝试解析错误 JSON
        try:
            err = resp.json()
            msg = err.get("message", err.get("code", str(err)))
        except Exception:
            msg = resp.text[:200]

        logger.error(f"TTS API 错误: status={resp.status_code} msg={msg}")
        raise RuntimeError(f"语音合成失败: {msg}")

    except httpx.RequestError as e:
        logger.error(f"TTS 请求异常: {e}")
        raise RuntimeError(f"语音合成服务不可达: {e}")


def synthesize_safe(
    text: str,
    voice: str = TTS_VOICE,
    model: str = TTS_MODEL,
    fmt: str = TTS_FORMAT,
) -> Optional[bytes]:
    """
    synthesize 的安全包装，不抛异常，失败返回 None。

    适用于不阻塞主流程的语音反馈场景。
    """
    try:
        return synthesize(text, voice=voice, model=model, fmt=fmt)
    except Exception as e:
        logger.error(f"TTS 失败（已忽略）: {e}")
        return None


# ── 预设回复模板 ─────────────────────────────────────────────────────

def tts_for_event_added(title: str, date: str, time: str) -> Optional[bytes]:
    """事件添加成功的语音反馈"""
    text = f"好的，已添加{date} {time}的{title}"
    return synthesize_safe(text)


def tts_for_event_deleted(title: str) -> Optional[bytes]:
    """事件删除成功的语音反馈"""
    text = f"已删除{title}"
    return synthesize_safe(text)


def tts_for_event_updated(title: str) -> Optional[bytes]:
    """事件更新成功的语音反馈"""
    text = f"已更新{title}"
    return synthesize_safe(text)


def tts_for_query_result(count: int, date: Optional[str] = None) -> Optional[bytes]:
    """查询结果的语音反馈"""
    if count == 0:
        text = f"{date or '该日期'}没有事件" if date else "没有找到事件"
    else:
        text = f"{date or '该日期'}共有{count}个事件" if date else f"找到{count}个事件"
    return synthesize_safe(text)

"""
DashScope TTS 语音合成模块。

将文本转换为语音，返回音频字节供前端播放。
支持 qwen3-tts-flash / cosyvoice-v3-flash 等模型。
"""

import asyncio
import time
from typing import Optional
from loguru import logger
import httpx
import edge_tts

from config import DASHSCOPE_API_KEY, TTS_MODEL, TTS_VOICE, TTS_FORMAT

DASHSCOPE_TTS_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"

# ── 音色列表（qwen3-tts 系列）────────────────────────────────────
VOICES = {
    "Cherry":   "晓晓（女声·温柔自然，推荐）",
    "Serena":   "晓伊（女声·活泼）",
    "Ethan":    "云希（男声·阳光）",
    "Dylan":    "云扬（男声·沉稳新闻）",
}

# edge-tts 音色 id 映射（微软神经网络语音，免费无需 key，国内可直连）
EDGE_VOICE_MAP = {
    "Cherry":  "zh-CN-XiaoxiaoNeural",
    "Serena": "zh-CN-XiaoyiNeural",
    "Ethan":  "zh-CN-YunxiNeural",
    "Dylan":  "zh-CN-YunyangNeural",
}


def _run_coro(coro):
    """在同步上下文里运行协程。无运行中事件循环时直接 asyncio.run；
    若已有运行中循环（被 async 上下文调用），则在独立线程跑新循环，
    避免「asyncio.run() cannot be called from a running event loop」崩溃。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def _synthesize_edge(text: str, voice_id: str, rate_percent: str = "+0%", retries: int = 3) -> bytes:
    """用 edge-tts（微软神经网络语音，免费）合成，返回 mp3 字节。

    微软服务端偶发 close 1006（限流 / IP 临时封禁 / 单音色抖动），一旦失败就会让前端
    回退到机械的浏览器 SAPI。这里做退避重试，且失败后轮换到其它中文神经音色，
    显著降低偶发抖动导致音色变差的概率。
    """
    async def _run(vid: str) -> bytes:
        communicate = edge_tts.Communicate(text, vid, rate=rate_percent)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)

    # 候选音色：首选目标音色，失败后轮换其它中文神经音色
    candidates: list[str] = [voice_id]
    for alt in EDGE_VOICE_MAP.values():
        if alt not in candidates:
            candidates.append(alt)

    last_err: Optional[Exception] = None
    for i in range(retries):
        vid = candidates[i % len(candidates)]
        try:
            audio = _run_coro(_run(vid))
            if audio:
                if i > 0:
                    logger.info(f"TTS(edge) 第{i + 1}次尝试成功 voice={vid} ({len(audio)} bytes)")
                return audio
            last_err = RuntimeError("edge-tts 返回空音频")
        except Exception as e:
            last_err = e
            logger.warning(f"edge-tts 第{i + 1}次失败 (voice={vid}): {str(e)[:140]}")
        if i < retries - 1:
            time.sleep(0.5 * (i + 1))   # 退避 0.5s / 1.0s
    raise last_err  # type: ignore[misc]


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

    # 1) edge-tts（免费、微软神经网络音色、无需 key）—— 主路径
    try:
        voice_id = EDGE_VOICE_MAP.get(
            voice, voice if str(voice).startswith("zh-") else "zh-CN-XiaoxiaoNeural"
        )
        rate_pct = f"{int(round((rate - 1.0) * 100)):+d}%"
        audio = _synthesize_edge(text, voice_id, rate_pct)
        if audio:
            logger.info(f"TTS(edge) 成功: {len(audio)} bytes voice={voice_id} rate={rate_pct}")
            return audio
    except Exception as e:
        logger.warning(f"edge-tts 失败，回退 DashScope: {e}")

    # 2) DashScope 兜底（需有效 DASHSCOPE_API_KEY；未配置时直接报错，避免空 Bearer 触发 400）
    if not DASHSCOPE_API_KEY:
        logger.error("edge-tts 多次失败且未配置 DASHSCOPE_API_KEY，本次无可用 TTS 后端（前端将回退浏览器语音）")
        raise RuntimeError("TTS 无可用后端：edge-tts 失败且 DASHSCOPE_API_KEY 未配置")
    payload = {
        "model": model,
        "input": {
            "text": text,
            "voice": voice,
            "language_type": "Chinese",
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

            if resp.status_code == 200:
                data = resp.json()
                audio = ((data.get("output") or {}).get("audio") or {})
                url = audio.get("url")
                b64 = audio.get("data")
                if url:
                    # qwen3-tts 返回的是临时音频 URL，需再下载一次
                    audio_resp = client.get(url)
                    if audio_resp.status_code == 200:
                        logger.info(f"TTS 成功: {len(audio_resp.content)} bytes")
                        return audio_resp.content
                    raise RuntimeError(f"音频下载失败: HTTP {audio_resp.status_code}")
                if b64:
                    import base64
                    raw = base64.b64decode(b64)
                    logger.info(f"TTS 成功: {len(raw)} bytes")
                    return raw
                raise RuntimeError(f"语音合成返回缺少音频: {str(data)[:200]}")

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

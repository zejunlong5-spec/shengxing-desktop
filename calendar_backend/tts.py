"""
DashScope TTS 语音合成模块。

将文本转换为语音，返回音频字节供前端播放。
支持 qwen3-tts-flash / cosyvoice-v3-flash 等模型。
"""

import asyncio
import random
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


def _text_snippet(text: str, n: int = 60) -> str:
    """日志用：文本片段，避免日志里出现超长/隐私内容，并控制字符。"""
    t = (text or "").replace("\n", " ").strip()
    return t[:n] + ("…" if len(t) > n else "")


def _has_speakable_content(text: str) -> bool:
    """是否含有可发音字符（字母/汉字/数字）。

    纯标点、问号、省略号、emoji、Markdown 符号没有可朗读内容：
    edge-tts 对这类文本会稳定地「连接成功但不发音频」，重试多少次都一样；
    SAPI 则只写出 46 字节 WAV 头。必须在调用引擎前拦截，避免白等约 10 秒。
    """
    import unicodedata
    for ch in (text or ""):
        if unicodedata.category(ch)[0] in ("L", "N"):  # Letter / Number（含汉字）
            return True
    return False


def _wav_duration_ms(data: bytes) -> int:
    """返回 WAV 时长（毫秒）；无法解析时返回 -1（不据此判空）。"""
    try:
        import io
        import wave
        with wave.open(io.BytesIO(data), "rb") as wf:
            rate = wf.getframerate()
            frames = wf.getnframes()
            return int(frames * 1000 / rate) if rate else 0
    except Exception:
        return -1


# edge-tts 熔断：一次完整重试仍失败（通常是微软侧限流/网络中断）后，
# 短时间内直接走 SAPI，避免长回复的每一句都重复等待 5~10 秒才出声。
_edge_circuit_open_until = 0.0
_EDGE_CIRCUIT_COOLDOWN = 15.0   # 网络波动一般 5~10s 恢复，15s 足够避免雪崩、又不长时间走机器声


def _synthesize_edge(text: str, voice_id: str, rate_percent: str = "+0%", retries: int = 2) -> bytes:
    """用 edge-tts（微软神经网络语音，免费）合成，返回 mp3 字节。

    微软服务端偶发 close 1006 / 不发音频（限流 / IP 临时封禁 / 单音色抖动 / 网络抖动），
    一旦失败就会让前端回退到机械的系统语音。这里用同一音色做退避重试（3 次）并加入
    随机抖动，既降低偶发抖动导致无声音的概率，也避免重试成功后突然换成另一个发音人。
    失败日志会带上文本片段与长度，便于区分「内容不可读」与「服务端抖动」。
    """
    async def _run(vid: str) -> bytes:
        communicate = edge_tts.Communicate(text, vid, rate=rate_percent)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)

    # 重试始终使用用户选定的同一个音色。
    # 之前失败后轮换晓伊/云希等发音人，会让用户听到「说着说着突然换人」。
    global _edge_circuit_open_until
    if time.monotonic() < _edge_circuit_open_until:
        raise RuntimeError("edge-tts 熔断中（近期连续失败，暂时走本地语音）")

    vid = voice_id
    snippet = _text_snippet(text)
    last_err: Optional[Exception] = None
    for i in range(retries):
        try:
            audio = _run_coro(_run(vid))
            if audio:
                if i > 0:
                    logger.info(f"TTS(edge) 第{i + 1}次尝试成功 voice={vid} ({len(audio)} bytes) text={snippet!r}")
                _edge_circuit_open_until = 0.0   # 成功则关闭熔断
                return audio
            last_err = RuntimeError("edge-tts 返回空音频")
            logger.warning(
                f"edge-tts 第{i + 1}次返回空音频 (voice={vid}, len={len(text)}) text={snippet!r}"
            )
        except Exception as e:
            last_err = e
            logger.warning(
                f"edge-tts 第{i + 1}次失败 (voice={vid}, len={len(text)}): {str(e)[:140]} text={snippet!r}"
            )
        if i < retries - 1:
            # 退避 0.4s / 0.8s + 随机抖动，避免固定节奏被服务端限流
            time.sleep(0.4 * (i + 1) + random.uniform(0, 0.25))
    # 完整重试仍失败：打开短时熔断，后续句子直接走 SAPI，不再逐句空等
    _edge_circuit_open_until = time.monotonic() + _EDGE_CIRCUIT_COOLDOWN
    logger.warning(f"edge-tts 连续 {retries} 次失败，熔断 {_EDGE_CIRCUIT_COOLDOWN:.0f}s，期间直接使用本地语音")
    raise last_err  # type: ignore[misc]


def _synthesize_sapi(text: str, rate: float = 1.0) -> Optional[bytes]:
    """Windows SAPI 本地兜底（pywin32，无需网络/key）。返回 wav 字节，失败返回 None。

    仅当 edge-tts 与 DashScope 均不可用时调用，保证「一定有声音」。
    用 pywin32 而非 pyttsx3（后者依赖 comtypes 生成 SpeechLib，在部分机器上初始化失败）。
    """
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except ImportError:
        return None
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        # 优先选中文音色
        try:
            for v in voice.GetVoices():
                desc = str(v.GetDescription())
                if "Chinese" in desc or "Huihui" in desc or "中文" in desc:
                    voice.Voice = v
                    break
        except Exception:
            pass
        # SAPI Rate 范围 -10..10；入参 rate 0.5..2.0 → 线性映射
        try:
            voice.Rate = max(-10, min(10, int(round((rate - 1.0) * 10))))
        except Exception:
            pass

        import os
        import tempfile

        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp.close()
        try:
            stream.Open(tmp.name, 3, False)  # SSFMCreateForWrite = 3
            voice.AudioOutputStream = stream
            voice.Speak(text, 0)  # SVSFDefault = 0，同步朗读
            stream.Close()
            with open(tmp.name, "rb") as f:
                data = f.read()
            duration_ms = _wav_duration_ms(data)
            if duration_ms == 0:
                # 纯标点/问号或 SAPI 未发声时只写出 46 字节 WAV 头。
                # 必须判为空音频，不能当成功返回 200，否则前端会「静默播放」。
                logger.warning(
                    f"TTS(SAPI) 未生成任何音频帧 ({len(data)}B) text={_text_snippet(text)!r}"
                )
                return None
            return data if data else None
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
    except Exception as e:
        logger.warning(f"TTS(SAPI) 兜底失败: {str(e)[:140]} text={_text_snippet(text)!r}")
        return None
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def synthesize(
    text: str,
    voice: str = TTS_VOICE,
    model: str = TTS_MODEL,
    fmt: str = TTS_FORMAT,
    rate: float = 1.0,
    volume: int = 50,
    prefer_local: bool = False,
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

    # 纯标点/问号/emoji/Markdown 符号没有可发音字符，所有引擎都只会返回空音频。
    # 立即失败，避免 edge 重试十余秒后用户仍听不到任何声音。
    if not _has_speakable_content(text):
        logger.info(f"TTS 跳过无可发音内容: {_text_snippet(text)!r}")
        raise ValueError("没有可朗读的内容（仅含标点或符号）")

    # 0) 快速本地播报（识物/表情/手势等需要「识别到就马上说」的短句）：
    #    edge-tts 在部分网络下要 7~11 秒才返回，等它出声早就不同步了；
    #    Windows 自带 SAPI 实测 ~0.7 秒出 wav，先走它，失败再走原链路。
    if prefer_local:
        local_audio = _synthesize_sapi(text, rate)
        if local_audio and len(local_audio) > 1024:
            logger.info(f"TTS(SAPI 快速) 成功: {len(local_audio)} bytes text={_text_snippet(text)!r}")
            return local_audio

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

    # 2) DashScope 兜底（需有效 DASHSCOPE_API_KEY；未配置或失败时不报错，继续走 SAPI）
    if DASHSCOPE_API_KEY:
        try:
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
            logger.info(f"TTS 合成(DashScope): model={model} voice={voice} text='{text[:40]}...'")
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(DASHSCOPE_TTS_URL, json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    audio = ((data.get("output") or {}).get("audio") or {})
                    url = audio.get("url")
                    b64 = audio.get("data")
                    if url:
                        audio_resp = client.get(url)
                        if audio_resp.status_code == 200:
                            logger.info(f"TTS(DashScope) 成功: {len(audio_resp.content)} bytes")
                            return audio_resp.content
                        raise RuntimeError(f"音频下载失败: HTTP {audio_resp.status_code}")
                    if b64:
                        import base64
                        raw = base64.b64decode(b64)
                        logger.info(f"TTS(DashScope) 成功: {len(raw)} bytes")
                        return raw
                    raise RuntimeError(f"语音合成返回缺少音频: {str(data)[:200]}")
                try:
                    err = resp.json()
                    msg = err.get("message", err.get("code", str(err)))
                except Exception:
                    msg = resp.text[:200]
                logger.warning(f"TTS(DashScope) 错误 status={resp.status_code} msg={msg}，回退 SAPI")
        except httpx.RequestError as e:
            logger.warning(f"TTS(DashScope) 请求异常，回退 SAPI: {e}")
        except Exception as e:
            logger.warning(f"TTS(DashScope) 失败，回退 SAPI: {e}")
    else:
        logger.info("未配置 DASHSCOPE_API_KEY，跳过 DashScope，回退 SAPI 本地兜底")

    # 3) sherpa-onnx 离线神经语音（随包 VITS 中文模型，断网也有自然音色）。
    #    只接管较短文本；模型缺失 / 合成失败 / 长文本都返回 None，落到 SAPI 兜底。
    try:
        import offline_tts
        audio = offline_tts.synthesize_wav(text, rate=rate)
        if audio and len(audio) > 1024:
            logger.info(f"TTS(sherpa-offline) 成功: {len(audio)} bytes text={_text_snippet(text)!r}")
            return audio
    except Exception as e:  # noqa: BLE001
        logger.warning(f"TTS(sherpa-offline) 异常，回退 SAPI: {e}")

    # 4) SAPI 本地兜底（Windows 内置中文语音，无需网络/key）
    audio = _synthesize_sapi(text, rate)
    if audio and len(audio) > 1024:
        logger.info(f"TTS(SAPI) 兜底成功: {len(audio)} bytes text={_text_snippet(text)!r}")
        return audio
    if audio:
        # 后端若脱离桌面/音频会话运行，SAPI 可能只写出 WAV 头（约 46 字节）而无真实语音；
        # 这种「空音频」不能算成功，否则前端会播放静音且不再触发浏览器兜底
        logger.warning(f"TTS(SAPI) 返回音频过短({len(audio)} bytes，疑似未生成有效语音)，视为失败")

    raise RuntimeError("TTS 无可用后端：edge-tts / DashScope / sherpa离线 / SAPI 均失败或返回空音频（前端将回退浏览器语音）")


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

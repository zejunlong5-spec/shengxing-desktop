"""千问 Qwen3-ASR-Flash 在线语音识别（方言/口音更稳，实时低延迟）。

仅在 ASR_CLOUD=qwen 时由 asr_service 启用；失败/超时/空结果由上层熔断并回退
本地 SenseVoice。密钥只从环境变量读（QWEN_API_KEY，其次 DASHSCOPE_API_KEY），
不写死、不写日志；音频以 data URL 内联提交，不落盘。
"""

import base64
import io
import os
import threading
import wave

import requests
from loguru import logger
from requests.adapters import HTTPAdapter

from cloud_asr import AsrResult, _to_pcm

_ENDPOINT = os.getenv(
    "QWEN_ASR_ENDPOINT",
    "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
)
_MODEL = os.getenv("QWEN_ASR_MODEL", "qwen3-asr-flash")
_TIMEOUT = float(os.getenv("QWEN_ASR_TIMEOUT", "12"))
# 留空：由模型自动判断语种/方言；可设 zh（普/川/闽南/吴）或 yue（粤语）提升对应准确率
_LANGUAGE = (os.getenv("QWEN_ASR_LANGUAGE") or "").strip()
_MAX_BYTES = 20 * 1024 * 1024
# 单次上限 60 秒：语音指令/字幕单句足够；更长音频回退本地分段
_MAX_PCM_BYTES = 60 * 16000 * 2

_session_local = threading.local()


def _get_session() -> requests.Session:
    session = getattr(_session_local, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=16, max_retries=0)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _session_local.session = session
    return session


def _extract_text(payload: dict) -> str:
    """从 OpenAI 兼容 chat.completions 响应里取识别文本。"""
    try:
        choices = payload.get("choices") or []
        if not choices:
            return ""
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or ""))
            return "".join(parts).strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    api_key = (os.getenv("QWEN_API_KEY") or os.getenv("DASHSCOPE_API_KEY") or "").strip()
    if not api_key:
        raise EnvironmentError("未配置 QWEN_API_KEY，跳过千问 ASR")
    if not audio_bytes:
        return AsrResult(text="", confidence=0.0, raw_text="")
    if len(audio_bytes) > _MAX_BYTES:
        raise ValueError("音频超过千问 ASR 20MB 限制")

    # 统一转 16k/16bit/mono WAV，前端 WebM / 任意采样率 WAV 都能提交
    pcm = _to_pcm(audio_bytes)
    if len(pcm) > _MAX_PCM_BYTES:
        raise ValueError("音频超过千问 ASR 单次 60 秒限制，改用本地识别")
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(pcm)
    b64 = base64.b64encode(wav_buf.getvalue()).decode("ascii")

    asr_options = {"enable_itn": True}
    if _LANGUAGE:
        asr_options["language"] = _LANGUAGE
    payload = {
        "model": _MODEL,
        "messages": [{
            "role": "user",
            "content": [{
                "type": "input_audio",
                "input_audio": {"data": "data:audio/wav;base64," + b64},
            }],
        }],
        "asr_options": asr_options,
    }
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
    }
    try:
        resp = _get_session().post(
            _ENDPOINT, json=payload, headers=headers, timeout=_TIMEOUT
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"千问 ASR 网络错误: {type(exc).__name__}") from exc

    if resp.status_code >= 400:
        detail = ""
        try:
            err = resp.json().get("error") or {}
            detail = f" code={err.get('code', '')} message={str(err.get('message', ''))[:160]}"
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"千问 ASR HTTP {resp.status_code}{detail}")

    try:
        body = resp.json()
    except ValueError as exc:
        raise RuntimeError("千问 ASR 返回非 JSON 响应") from exc

    text = _extract_text(body)
    if not text:
        logger.info("千问 ASR 返回空文本")
        return AsrResult(text="", confidence=0.0, raw_text="")
    logger.info(f"千问 ASR 识别: {text!r}")
    # 在线接口不提供句级置信度；0.9 仅表示通道成功，不代表准确率统计
    return AsrResult(text=text, confidence=0.9, raw_text=text)
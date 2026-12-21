"""智谱 GLM-ASR 在线语音识别。

仅在显式设置 ASR_CLOUD=zhipu 时由 asr_service 启用；失败或空结果由上层回退
本地 ASR。密钥只从环境变量/运行目录 .env 读取，不写死、不写日志。
"""

import io
import json
import os
import threading
import uuid
import wave

import requests
from loguru import logger
from requests.adapters import HTTPAdapter

from cloud_asr import AsrResult, _to_pcm

# 默认智谱官方 endpoint；可通过 ZHIPU_ASR_ENDPOINT 覆盖（便于排障/熔断回退测试）。
_ENDPOINT = os.getenv("ZHIPU_ASR_ENDPOINT", "https://open.bigmodel.cn/api/paas/v4/audio/transcriptions")
_MODEL = os.getenv("ZHIPU_ASR_MODEL", "glm-asr-2512")
_TIMEOUT = float(os.getenv("ZHIPU_ASR_TIMEOUT", "15"))  # 默认 15s（之前 8s 太短，网络抖动易超时）
_MAX_BYTES = 24 * 1024 * 1024
_MAX_PCM_BYTES = 30 * 16000 * 2

# 线程局部 Session：to_thread 的工作线程会复用，从而复用 TLS 连接；
# 同时避免多线程共享同一个 requests.Session 的可变状态。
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


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    api_key = (os.getenv("ZHIPU_API_KEY") or "").strip()
    if not api_key:
        raise EnvironmentError("未配置 ZHIPU_API_KEY，跳过智谱 ASR")
    if not audio_bytes:
        return AsrResult(text="", confidence=0.0, raw_text="")
    if len(audio_bytes) > _MAX_BYTES:
        raise ValueError("音频超过智谱 ASR 25MB 限制")

    # 平台会按文件后缀校验格式；统一转成 16k/16bit/mono WAV，兼容前端 WebM。
    pcm = _to_pcm(audio_bytes)
    if len(pcm) > _MAX_PCM_BYTES:
        raise ValueError("音频超过智谱 ASR 30 秒限制，改用本地识别")
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(pcm)
    audio_bytes = wav_buf.getvalue()

    boundary = "----sxasr" + uuid.uuid4().hex
    body = bytearray()
    for name, value in (("model", _MODEL), ("stream", "false")):
        body.extend(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    body.extend(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; '
        'filename="voice.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n".encode("utf-8")
    )
    body.extend(audio_bytes)
    body.extend(f"\r\n--{boundary}--\r\n".encode("ascii"))

    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    try:
        resp = _get_session().post(
            _ENDPOINT, data=bytes(body), headers=headers, timeout=_TIMEOUT
        )
    except requests.RequestException as exc:
        # 保持上层只看到“通道失败”，由 asr_service 计数熔断并回退本地。
        raise RuntimeError(f"智谱 ASR 网络错误: {type(exc).__name__}") from exc

    if resp.status_code >= 400:
        # 只提取平台错误码/消息，不记录请求头、密钥或音频内容。
        detail = ""
        try:
            payload = resp.json()
            err = payload.get("error") or payload
            code = err.get("code") if isinstance(err, dict) else ""
            msg = err.get("message") if isinstance(err, dict) else ""
            detail = f" code={code} message={str(msg)[:160]}"
        except Exception:
            pass
        raise RuntimeError(f"智谱 ASR HTTP {resp.status_code}{detail}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError("智谱 ASR 返回非 JSON 响应") from exc

    text = str(payload.get("text") or "").strip()
    if not text:
        logger.info("智谱 ASR 返回空文本")
        return AsrResult(text="", confidence=0.0, raw_text="")
    logger.info(f"智谱 ASR 识别: {text!r}")
    # 在线接口不提供可校准的句级置信度；用 0.9 仅表示该通道成功，不代表 CER。
    return AsrResult(text=text, confidence=0.9, raw_text=text)

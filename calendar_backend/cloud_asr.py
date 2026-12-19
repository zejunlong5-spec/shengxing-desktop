"""阿里云在线语音识别（NLS 一句话识别）。

本模块同时提供各 ASR 后端共用的两样东西：
- AsrResult：统一的识别结果结构（text / confidence / raw_text）；
- _to_pcm：把前端上传的任意音频转成 16kHz/16bit/单声道 PCM。

_to_pcm 的转换顺序（逐级降级，绝不把压缩字节冒充 PCM 送进 VAD/Whisper）：
1. 16k/16bit/单声道 WAV：直接用标准库 wave 提取，不启动任何外部进程；
2. 其它音频（8k WAV、OGG、MP3、WebM 等）：优先用 PyAV 在进程内解码并重采样；
3. PyAV 失败：回退 ffmpeg（imageio-ffmpeg 自带的二进制或系统 PATH）；
4. 连 ffmpeg 都没有：抛 AudioConversionError，由上层提示/回退本地后端。

阿里云通道仅在 ASR_BACKEND=aliyun 时由 asr_service 加载，需要：
- ALI_NLS_APP_KEY：智能语音交互控制台的项目 Appkey；
- ALIBABA_ACCESS_KEY_ID / ALIBABA_ACCESS_KEY_SECRET：用于换取 NLS Token。
缺少凭据或未安装可选 SDK 时抛 EnvironmentError，上层会回退 Vosk。
注意：该在线通道依赖外网，当前 Linux 沙箱无法做真实联网验证。
"""

import io
import json
import os
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import dataclass

from loguru import logger

# 统一输出格式：16kHz / 16bit / 单声道
_TARGET_RATE = 16000
_TARGET_WIDTH = 2
_TARGET_CHANNELS = 1

# 阿里云 NLS 一句话识别默认参数
_NLS_URL = os.getenv("ALI_NLS_URL", "wss://nls-gateway.cn-shanghai.aliyuncs.com/ws/v1")
_NLS_TIMEOUT = float(os.getenv("ALI_NLS_TIMEOUT", "10"))
_NLS_CHUNK_BYTES = 3200 * 2   # 每包 200ms，避免单条 websocket 消息过大


class AudioConversionError(RuntimeError):
    """音频无法忠实转换为 16k/16bit/单声道 PCM。"""


@dataclass
class AsrResult:
    """所有 ASR 后端统一的返回结构。"""
    text: str
    confidence: float = 0.0
    raw_text: str = ""


def _find_ffmpeg():
    """按 FFMPEG_BINARY → PATH → imageio-ffmpeg 的顺序查找 ffmpeg。"""
    override = (os.getenv("FFMPEG_BINARY") or "").strip()
    if override:
        return override
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _wav_to_pcm(audio_bytes: bytes):
    """16k/16bit/单声道 WAV 直接提帧；不是该格式返回 None 交给后续解码。"""
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wav_file:
            if (
                wav_file.getnchannels() == _TARGET_CHANNELS
                and wav_file.getsampwidth() == _TARGET_WIDTH
                and wav_file.getframerate() == _TARGET_RATE
            ):
                return wav_file.readframes(wav_file.getnframes())
    except (wave.Error, EOFError, OSError):
        pass
    return None


def _pyav_to_pcm(audio_bytes: bytes):
    """用 PyAV 在进程内解码并重采样为 16k PCM；失败返回 None。"""
    try:
        import av
        from av.audio.resampler import AudioResampler
    except Exception:
        return None
    try:
        with av.open(io.BytesIO(audio_bytes)) as container:
            stream = next(
                (s for s in container.streams if s.type == "audio"), None
            )
            if stream is None:
                return None
            resampler = AudioResampler(
                format="s16", layout="mono", rate=_TARGET_RATE
            )
            chunks = []

            def _collect(frames):
                if frames is None:
                    return
                if not isinstance(frames, (list, tuple)):
                    frames = [frames]
                for frame in frames:
                    chunks.append(frame.to_ndarray().tobytes())

            for frame in container.decode(stream):
                _collect(resampler.resample(frame))
            # 冲刷重采样器里剩余的样本，保证尾部不被截断
            _collect(resampler.resample(None))
            return b"".join(chunks)
    except Exception:
        return None


def _ffmpeg_to_pcm(audio_bytes: bytes, ffmpeg: str = None) -> bytes:
    """用 ffmpeg 管道解码为 16k/16bit/单声道 PCM。"""
    ffmpeg = ffmpeg or _find_ffmpeg()
    if not ffmpeg:
        raise AudioConversionError(
            "未找到 ffmpeg，无法解码非 16k WAV 音频；"
            "请安装 imageio-ffmpeg 或设置 FFMPEG_BINARY"
        )
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0",
        "-vn", "-f", "s16le", "-acodec", "pcm_s16le",
        "-ac", str(_TARGET_CHANNELS), "-ar", str(_TARGET_RATE),
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd, input=audio_bytes,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioConversionError(f"ffmpeg 解码失败: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or b"").decode("utf-8", "ignore").strip()[:200]
        raise AudioConversionError(
            f"ffmpeg 解码失败（returncode={proc.returncode}）: {detail}"
        )
    return proc.stdout or b""


def _to_pcm(audio_bytes: bytes) -> bytes:
    """任意音频字节 → 16k/16bit/单声道小端 PCM。

    绝不在解码失败时返回原始压缩字节（那会被 VAD/Whisper 当成噪声 PCM）。
    """
    if not audio_bytes:
        return b""
    pcm = _wav_to_pcm(audio_bytes)
    if pcm is not None:
        return pcm
    pcm = _pyav_to_pcm(audio_bytes)
    if pcm is not None:
        return pcm
    return _ffmpeg_to_pcm(audio_bytes)


# ── 阿里云 NLS Token 缓存 ─────────────────────────────────────────
# CreateToken 走阿里云 POP 外网；缓存到过期前 60 秒，避免每次识别都换票。
_TOKEN = None
_TOKEN_EXPIRES_AT = 0.0
_TOKEN_LOCK = threading.Lock()


def _get_token() -> str:
    """获取（并缓存）NLS Token；双检锁保证并发首次访问只换一次票。"""
    global _TOKEN, _TOKEN_EXPIRES_AT
    ak_id = (os.getenv("ALIBABA_ACCESS_KEY_ID") or "").strip()
    ak_secret = (os.getenv("ALIBABA_ACCESS_KEY_SECRET") or "").strip()
    if not ak_id or not ak_secret:
        raise EnvironmentError(
            "未配置 ALIBABA_ACCESS_KEY_ID / ALIBABA_ACCESS_KEY_SECRET，跳过阿里云 ASR"
        )
    now = time.time()
    if _TOKEN and now < _TOKEN_EXPIRES_AT - 60:
        return _TOKEN
    with _TOKEN_LOCK:
        now = time.time()
        if _TOKEN and now < _TOKEN_EXPIRES_AT - 60:
            return _TOKEN
        try:
            from aliyunsdkcore.client import AcsClient
            from aliyunsdkcore.request import CommonRequest
        except ImportError as exc:
            raise EnvironmentError(
                "未安装阿里云 SDK，请执行 "
                "pip install alibabacloud-nls-python-sdk aliyun-python-sdk-core"
            ) from exc

        client = AcsClient(ak_id, ak_secret, "cn-shanghai")
        request = CommonRequest()
        request.set_method("POST")
        request.set_domain("nls-meta.cn-shanghai.aliyuncs.com")
        request.set_version("2019-02-28")
        request.set_action_name("CreateToken")
        try:
            payload = json.loads(client.do_action_with_exception(request))
        except Exception as exc:
            # 不记录密钥，只暴露异常类型，交由上层熔断/回退
            raise RuntimeError(f"阿里云 Token 获取失败: {type(exc).__name__}") from exc
        token_info = payload.get("Token") or {}
        token = token_info.get("Id")
        if not token:
            raise RuntimeError("阿里云 Token 响应缺少 Id 字段")
        _TOKEN = token
        _TOKEN_EXPIRES_AT = float(token_info.get("ExpireTime") or (now + 3600))
        return token


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """阿里云 NLS 一句话识别：音频字节 → 文本。

    依赖外网，未在离线沙箱验证；缺少配置/SDK 时抛错，由 asr_service 回退 Vosk。
    """
    appkey = (os.getenv("ALI_NLS_APP_KEY") or "").strip()
    if not appkey:
        raise EnvironmentError("未配置 ALI_NLS_APP_KEY，跳过阿里云 ASR")
    if not audio_bytes:
        return AsrResult(text="", confidence=0.0, raw_text="")

    pcm = _to_pcm(audio_bytes)
    if not pcm:
        return AsrResult(text="", confidence=0.0, raw_text="")

    try:
        import nls
    except ImportError as exc:
        raise EnvironmentError(
            "未安装阿里云 NLS SDK，请执行 "
            "pip install alibabacloud-nls-python-sdk aliyun-python-sdk-core"
        ) from exc

    token = _get_token()
    state = {}
    done = threading.Event()

    def _on_completed(message, *args):
        state["completed"] = message
        done.set()

    def _on_error(message, *args):
        state["error"] = message
        done.set()

    recognizer = nls.NlsSpeechRecognizer(
        url=_NLS_URL,
        token=token,
        appkey=appkey,
        on_completed=_on_completed,
        on_error=_on_error,
    )
    try:
        recognizer.start(
            aformat="pcm",
            sample_rate=_TARGET_RATE,
            ch=_TARGET_CHANNELS,
            enable_punctuation_prediction=True,
            enable_inverse_text_normalization=True,
            timeout=_NLS_TIMEOUT,
        )
        for i in range(0, len(pcm), _NLS_CHUNK_BYTES):
            recognizer.send_audio(pcm[i: i + _NLS_CHUNK_BYTES])
        recognizer.stop(timeout=_NLS_TIMEOUT)
        done.wait(timeout=_NLS_TIMEOUT)
    finally:
        try:
            recognizer.shutdown()
        except Exception:
            pass

    if "error" in state:
        raise RuntimeError(f"阿里云 ASR 失败: {str(state['error'])[:160]}")

    try:
        message = json.loads(state.get("completed") or "{}")
        payload = message.get("payload") or {}
        text = str(payload.get("result") or "").strip()
        confidence = float(payload.get("confidence") or 0.0)
    except (TypeError, ValueError, json.JSONDecodeError):
        raise RuntimeError("阿里云 ASR 返回无法解析的结果")

    if not text:
        logger.info("阿里云 ASR 返回空文本")
        return AsrResult(text="", confidence=0.0, raw_text="")
    logger.info(f"阿里云 ASR 识别: {text!r}")
    return AsrResult(text=text, confidence=confidence, raw_text=text)

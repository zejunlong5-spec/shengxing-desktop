"""语音识别公共类型与音频格式转换。

本模块是 whisper_asr / zhipu_asr / local_asr / asr_service 的共同依赖，只做两件事：
- 定义 ASR 结果类型 AsrResult（各后端统一返回它）；
- 把前端上传的音频字节统一转成 16kHz / 16bit / 单声道 PCM。

转换规则（顺序固定，避免把压缩字节冒充 PCM 送进 VAD/Whisper）：
1. 已经是 16k 单声道 16bit WAV → 直接用 wave 解出 PCM，不走 ffmpeg；
2. 其它位宽的 WAV → 用 numpy 在进程内重采样到 16k（不依赖外部 ffmpeg）；
3. 其余格式（WebM/Opus 等）→ 调 ffmpeg 解码；没有 ffmpeg 或解码失败一律抛
   AudioConversionError，绝不把原始压缩字节当 PCM 返回。
"""

import io
import shutil
import subprocess
import wave
from dataclasses import dataclass

import numpy as np
from loguru import logger

_SAMPLE_RATE = 16000


class AudioConversionError(RuntimeError):
    """音频无法转成 PCM。上层据此回退其它 ASR 通道或给用户明确提示。"""


@dataclass
class AsrResult:
    """统一识别结果：text 是最终文本，confidence 0~1，raw_text 保留后端原文。"""

    text: str
    confidence: float = 0.0
    raw_text: str = ""


def _find_ffmpeg():
    """返回可用的 ffmpeg 路径；优先用 imageio-ffmpeg 自带的二进制（免用户安装）。"""
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and shutil.which(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def _ffmpeg_to_pcm(data: bytes) -> bytes:
    """用 ffmpeg 把任意受支持格式解码成 16k/16bit/单声道小端 PCM。"""
    exe = _find_ffmpeg()
    if not exe:
        raise AudioConversionError(
            "未找到 ffmpeg，无法解码该音频格式；请安装 ffmpeg 或改用 16k WAV 上传"
        )
    cmd = [
        exe, "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0",
        "-ac", "1", "-ar", str(_SAMPLE_RATE),
        "-f", "s16le", "-acodec", "pcm_s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            creationflags=0x08000000,  # CREATE_NO_WINDOW：ffmpeg 是控制台程序，不弹黑窗
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioConversionError(f"音频解码失败：{type(exc).__name__}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or b"")[:200].decode("utf-8", "replace")
        raise AudioConversionError(f"音频解码失败：{detail}")
    if not proc.stdout:
        raise AudioConversionError("音频解码失败：ffmpeg 未输出任何 PCM 数据")
    return proc.stdout


def _is_wav(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def _wav_params(data: bytes):
    """读取 WAV 参数与帧数据；不是合法 WAV 时返回 None，交给 ffmpeg 处理。"""
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            return (
                wf.readframes(wf.getnframes()),
                wf.getframerate(),
                wf.getnchannels(),
                wf.getsampwidth(),
            )
    except (wave.Error, EOFError):
        return None


def _resample_to_16k(pcm: bytes, rate: int, channels: int) -> bytes:
    """进程内把 16bit PCM 重采样到 16k 单声道。

    浏览器端固定上传 16k WAV，这里主要兜住外部工具产出的 8k/44.1k 录音，
    线性插值对语音识别足够；异常上抛由调用方转成 AudioConversionError。
    """
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if channels > 1:
        usable = (samples.size // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)
    if rate != _SAMPLE_RATE and samples.size:
        duration = samples.size / float(rate)
        target = max(1, int(round(duration * _SAMPLE_RATE)))
        src_idx = np.linspace(0.0, samples.size - 1, num=target)
        samples = np.interp(src_idx, np.arange(samples.size), samples).astype(np.float32)
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


def _to_pcm(audio_bytes: bytes) -> bytes:
    """音频字节 → 16kHz/16bit/单声道小端 PCM。"""
    if not audio_bytes:
        return b""
    if _is_wav(audio_bytes):
        params = _wav_params(audio_bytes)
        if params is not None:
            pcm, rate, channels, width = params
            if width != 2:
                # 8bit/24bit WAV 少见，交给 ffmpeg 统一处理，避免自己写位深转换
                return _ffmpeg_to_pcm(audio_bytes)
            if rate == _SAMPLE_RATE and channels == 1:
                return pcm
            try:
                return _resample_to_16k(pcm, rate, channels)
            except Exception as exc:  # noqa: BLE001 — 转采样失败不能让进程崩
                logger.warning(f"WAV 重采样失败，改走 ffmpeg: {exc}")
                return _ffmpeg_to_pcm(audio_bytes)
    return _ffmpeg_to_pcm(audio_bytes)


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """阿里云在线识别通道（ASR_BACKEND=aliyun 时才启用）。

    说明：本文件是仓库缺失后的重建版本，只补齐了各模块公共依赖（AsrResult /
    _to_pcm）。阿里云通道需要 alibabacloud-nls-python-sdk 与对应密钥，属于可选
    能力且默认不走（config.ASR_BACKEND 默认 whisper，失败回退 vosk）；此处明确
    报错而不是伪造结果，避免把"没识别"变成静默空文本。
    """
    raise RuntimeError(
        "阿里云 ASR 通道未实现：默认请使用 ASR_BACKEND=whisper（失败自动回退 vosk）；"
        "如需该通道，请恢复原始 cloud_asr.recognize_audio 实现"
    )

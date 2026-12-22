"""FunASR llama.cpp 语音识别后端（Windows x64 预编译 exe）。

相比 sherpa-onnx / vosk，中文准确率高 ~2.7 倍（CER 8% vs 22% on whisper.cpp），
内置 FSMN-VAD（避免之前 ffmpeg 解码失败导致 intent=None 的问题）。

架构：subprocess 调用 llama-funasr-sensevoice.exe，exe 直接输出纯文本。
音频输入：复用 cloud_asr._to_pcm 转 16k/16bit/mono PCM → 临时写 WAV → 喂给 exe。
"""

import os
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from loguru import logger

from cloud_asr import AsrResult, _to_pcm

# ── 路径 ──
_RUNTIME_DIR = Path(__file__).parent / "funasr_runtime"
_EXE = _RUNTIME_DIR / "bin" / "llama-funasr-sensevoice.exe"
_MODEL = _RUNTIME_DIR / "models" / "sensevoice-small-q8.gguf"
_VAD = _RUNTIME_DIR / "models" / "fsmn-vad.gguf"

# 并发锁：exe 单实例跑，串行化保证稳定
_RECOG_LOCK = threading.Lock()

# 懒加载可用性检查（启动时不炸，缺 exe/模型时识别抛可读错误）
_AVAILABLE = None
_CHECKED = False


def _check_available() -> bool:
    """检查 exe 和模型文件是否齐全。"""
    global _AVAILABLE, _CHECKED
    if _CHECKED:
        return _AVAILABLE
    _CHECKED = True
    if not _EXE.exists():
        logger.warning(f"FunASR exe 不存在：{_EXE}")
        _AVAILABLE = False
        return False
    if not _MODEL.exists():
        logger.warning(f"FunASR 模型不存在：{_MODEL}")
        _AVAILABLE = False
        return False
    if not _VAD.exists():
        logger.warning(f"FunASR VAD 模型不存在：{_VAD}")
        _AVAILABLE = False
        return False
    # 测试 exe 能跑
    try:
        r = subprocess.run(
            [str(_EXE), "--help"],
            capture_output=True, text=True, timeout=5,
            creationflags=0x08000000,  # CREATE_NO_WINDOW：pythonw 下不弹黑窗
        )
        _AVAILABLE = r.returncode == 0 or r.returncode == 1  # 1 也可能是正常 help
        if _AVAILABLE:
            logger.info(f"FunASR 就绪：exe={_EXE.name} model={_MODEL.name}")
    except Exception as e:
        logger.warning(f"FunASR exe 启动失败：{e}")
        _AVAILABLE = False
    return _AVAILABLE


def _pcm_to_wav(pcm: bytes, path: str) -> None:
    """PCM → WAV（16kHz / 16bit / mono），FunASR exe 需要 WAV 输入。"""
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm)


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """识别入口：audio_bytes → PCM → 临时 WAV → exe → 纯文本 → AsrResult。

    调用方是 asr_service._load_backend("funasr") 返回的函数，
    与 whisper_asr / local_asr / zhipu_asr 共享同一签名。
    """
    if not _check_available():
        raise RuntimeError(
            f"FunASR 不可用（exe/模型缺失或不可执行）。"
            f"需要：{_EXE.name} + {_MODEL.name} + {_VAD.name} 放在 {_RUNTIME_DIR}"
        )

    # 1. 转 PCM（复用公共转换器）
    pcm = _to_pcm(audio_bytes)
    if not pcm:
        return AsrResult(text="", confidence=0.0)

    # 2. 临时写 WAV
    tmpdir = tempfile.mkdtemp(prefix="funasr_")
    try:
        wav_path = os.path.join(tmpdir, "audio.wav")
        _pcm_to_wav(pcm, wav_path)

        # 3. subprocess 调用 exe（带锁串行化）
        with _RECOG_LOCK:
            cmd = [
                str(_EXE),
                "-m", str(_MODEL),
                "--vad", str(_VAD),
                "-a", wav_path,
            ]
            try:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    creationflags=0x08000000,  # CREATE_NO_WINDOW：pythonw 下不弹黑窗
                )
            except subprocess.TimeoutExpired:
                logger.error("FunASR 超时（30s）")
                return AsrResult(text="", confidence=0.0, raw_text="timeout")
            except FileNotFoundError:
                logger.error(f"FunASR exe 找不到：{_EXE}")
                return AsrResult(text="", confidence=0.0, raw_text="exe not found")

        # 4. 解析输出
        # FunASR exe 默认输出纯文本（中文识别结果），
        # 前面可能有一些日志行，纯文本是在 stdout 的最后一行
        raw_stdout = (result.stdout or "").strip()
        if result.returncode != 0 and not raw_stdout:
            # 失败且没输出 → 可能 stderr 有东西
            stderr_tail = (result.stderr or "").strip()[-200:]
            logger.warning(f"FunASR exit={result.returncode} stderr={stderr_tail}")
            return AsrResult(text="", confidence=0.0, raw_text=stderr_tail)

        # 取最后一行作为识别结果（exe 输出格式：先日志再一行最终文本）
        lines = [l for l in raw_stdout.splitlines() if l.strip()]
        text = lines[-1].strip() if lines else ""

        if not text:
            return AsrResult(text="", confidence=0.0, raw_text=raw_stdout)

        # FunASR 没有置信度输出，给个估算（识别到了就 0.8，空的 0.0）
        confidence = 0.8 if text else 0.0

        return AsrResult(text=text, confidence=confidence, raw_text=raw_stdout)

    finally:
        # 清理临时目录
        shutil.rmtree(tmpdir, ignore_errors=True)


def get_status() -> dict:
    """供状态接口查询：FunASR 可用性、模型、exe。"""
    return {
        "available": _check_available(),
        "exe": str(_EXE) if _EXE.exists() else None,
        "model": str(_MODEL) if _MODEL.exists() else None,
        "vad": str(_VAD) if _VAD.exists() else None,
    }

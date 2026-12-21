"""FunASR 流式 ASR 引擎（两层架构）。

层 1（torch）：from funasr import AutoModel + streaming=True，每连接独立 cache。
层 2（fallback）：funasr_asr.py 的 exe 批处理 + 滑窗重识别（延迟 ~400ms）。

外部接口（供 routes/voice.py 的 WebSocket 路由调用）：
    Recognizer = new_session()        # 返回识别会话对象（每连接独立）
    Recognizer.push(pcm_bytes)        # 喂一帧 PCM（16kHz/16bit/mono）
    Recognizer.flush() -> list[dict]  # 强制出 final（用于 finish 帧）
    Recognizer.close()                # 释放资源

内部回退策略：层 1 初始化失败（torch/funasr 未安装）自动走层 2，
            层 2 不可用时整个 new_session() 抛 RuntimeError。
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from typing import List, Optional

from loguru import logger

# 采样常量（与前端协议约定：16kHz / 16bit / mono PCM）
SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
CHANNELS = 1
BYTES_PER_SECOND = SAMPLE_RATE * BYTES_PER_SAMPLE * CHANNELS  # 32000

# 滑窗 fallback 阈值：累计 ≥ 500ms 触发一次 exe 重识别
_SLIDE_WINDOW_MS = 500
_SLIDE_WINDOW_BYTES = BYTES_PER_SECOND * _SLIDE_WINDOW_MS // 1000  # 16000

# 层 1 全局单例锁（torch 模型大，进程内只加载一次）
_TORCH_MODEL = None
_TORCH_LOCK = threading.Lock()


# ─────────────────────────────────────────────────────────────────────
# 层 1：torch FunASR 流式
# ─────────────────────────────────────────────────────────────────────

def _try_load_torch_model() -> Optional[object]:
    """尝试懒加载 torch funasr AutoModel（进程内单例）。

    返回 AutoModel 实例，或 None 表示层 1 不可用（未安装 / 加载失败）。
    """
    global _TORCH_MODEL
    if _TORCH_MODEL is not None:
        return _TORCH_MODEL
    with _TORCH_LOCK:
        if _TORCH_MODEL is not None:
            return _TORCH_MODEL
        try:
            import torch            # noqa: F401
            from funasr import AutoModel
        except ImportError:
            logger.info("torch/funasr 未安装，流式层 1 不可用，走层 2 fallback")
            return None
        except Exception as e:
            logger.warning(f"funasr 导入异常: {e}")
            return None

        try:
            _TORCH_MODEL = AutoModel(
                model="paraformer-zh-streaming",
                model_revision="v2.0.4",
                vad_model="fsmn-vad",
                vad_model_revision="v2.0.4",
            )
            logger.info("torch FunASR 流式模型加载完成")
            return _TORCH_MODEL
        except Exception as e:
            logger.warning(f"torch FunASR 流式模型加载失败: {e}，走层 2 fallback")
            _TORCH_MODEL = None
            return None


class _TorchStreamingRecognizer:
    """层 1 识别器：每连接独立 cache。"""

    def __init__(self):
        model = _try_load_torch_model()
        if model is None:
            raise RuntimeError("layer 1 unavailable")
        self._model = model
        # 每连接独立 cache 列表（paraformer-zh-streaming 需要）
        self._cache = {}
        self._partial: str = ""

    def push(self, pcm: bytes) -> List[dict]:
        """喂一帧 PCM，返回当前 partial（可能为空）。"""
        if not pcm:
            return []
        try:
            result = self._model.generate(
                input=pcm,
                cache=self._cache,
                is_final=False,
                chunk_size=512,
            )
            text = _extract_text(result)
            if text and text != self._partial:
                self._partial = text
                return [{"type": "partial", "text": text, "is_final": False}]
            return []
        except Exception as e:
            logger.warning(f"torch stream push 异常: {e}")
            return []

    def flush(self) -> List[dict]:
        """强制 final（用于 finish 帧）。"""
        try:
            result = self._model.generate(
                input=b"",
                cache=self._cache,
                is_final=True,
                chunk_size=512,
            )
            text = _extract_text(result) or self._partial
            self._cache = {}
            self._partial = ""
            if text:
                return [{"type": "final", "text": text}]
            return []
        except Exception as e:
            logger.warning(f"torch stream flush 异常: {e}")
            self._cache = {}
            return []

    def close(self) -> None:
        self._cache = {}
        self._partial = ""


def _extract_text(result) -> str:
    """从 funasr AutoModel.generate() 输出里安全取出文本。"""
    if not result:
        return ""
    # funasr 返回 list[dict]，每个 dict 含 'text' 键
    try:
        if isinstance(result, list):
            parts = []
            for item in result:
                if isinstance(item, dict):
                    t = item.get("text") or ""
                    parts.append(t)
            return "".join(parts).strip()
        if isinstance(result, dict):
            return (result.get("text") or "").strip()
    except Exception:
        pass
    return ""


# ─────────────────────────────────────────────────────────────────────
# 层 2：批处理滑窗 fallback
# ─────────────────────────────────────────────────────────────────────

def _exe_available() -> bool:
    """检查 funasr_asr exe 后端是否就绪（复用其模块函数）。"""
    try:
        import funasr_asr
        return funasr_asr._check_available()
    except Exception as e:
        logger.warning(f"funasr_asr 模块不可用: {e}")
        return False


class _SlideWindowRecognizer:
    """层 2 识别器：累计 PCM → 到阈值 → 全量 exe 重识别。"""

    def __init__(self):
        if not _exe_available():
            raise RuntimeError("layer 2 (exe) unavailable")
        self._buf = bytearray()
        self._last_text: str = ""
        self._start_ts = time.perf_counter()

    def push(self, pcm: bytes) -> List[dict]:
        if not pcm:
            return []
        self._buf.extend(pcm)
        # 未到阈值不触发 exe，避免过量调用
        if len(self._buf) < _SLIDE_WINDOW_BYTES:
            return []
        return self._recompute_partial()

    def _recompute_partial(self) -> List[dict]:
        """用 exe 识别当前累计 buffer，返回 partial 结果。"""
        import funasr_asr
        duration_ms = len(self._buf) * 1000 // BYTES_PER_SECOND

        # 太短不值得跑（< 200ms 静音可能性大）
        if duration_ms < 200:
            return []

        tmpdir = tempfile.mkdtemp(prefix="funasr_ws_")
        try:
            wav_path = os.path.join(tmpdir, "chunk.wav")
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(BYTES_PER_SAMPLE)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(bytes(self._buf))

            # exe 串行化（_RECOG_LOCK）——和 funasr_asr.py 保持一致
            with funasr_asr._RECOG_LOCK:
                result = funasr_asr.recognize_audio(open(wav_path, "rb").read())

            text = (result.text or "").strip()
            if text and text != self._last_text:
                self._last_text = text
                return [{"type": "partial", "text": text, "is_final": False}]
            return []
        except Exception as e:
            logger.warning(f"slide window recompute 异常: {e}")
            return []
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    def flush(self) -> List[dict]:
        """finish 帧：对全部 buffer 做一次 final 识别。"""
        if not self._buf:
            return []

        # 先跑一次 partial 刷新
        parts = self._recompute_partial()
        # _recompute_partial 可能因为 buffer < 阈值而跳过 —— 此时也要强制跑
        if not parts:
            parts = self._force_recompute_final()
        else:
            # 已经有 partial，再做一次 final（可能更准确）
            parts = self._force_recompute_final()

        # 清空 buffer 等待下一次 session
        self._buf.clear()
        self._last_text = ""
        return parts

    def _force_recompute_final(self) -> List[dict]:
        """忽略阈值强制识别当前 buffer，返回 final 帧。"""
        import funasr_asr
        duration_ms = len(self._buf) * 1000 // BYTES_PER_SECOND
        tmpdir = tempfile.mkdtemp(prefix="funasr_ws_final_")
        try:
            wav_path = os.path.join(tmpdir, "final.wav")
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(BYTES_PER_SAMPLE)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(bytes(self._buf))

            with funasr_asr._RECOG_LOCK:
                result = funasr_asr.recognize_audio(open(wav_path, "rb").read())

            text = (result.text or "").strip()
            if text:
                return [{"type": "final", "text": text, "duration_ms": duration_ms}]
            return []
        except Exception as e:
            logger.warning(f"slide window final 异常: {e}")
            return []
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    def close(self) -> None:
        self._buf.clear()
        self._last_text = ""


# ─────────────────────────────────────────────────────────────────────
# 对外工厂：每连接调一次
# ─────────────────────────────────────────────────────────────────────

class Session:
    """统一识别会话，屏蔽层 1 / 层 2 差异。"""

    def __init__(self, impl):
        self._impl = impl
        self.backend = "torch_stream" if isinstance(impl, _TorchStreamingRecognizer) else "exe_slide"

    def push(self, pcm_bytes: bytes) -> List[dict]:
        """喂一帧 PCM，返回 partial / final 列表（空列表表示当前帧没新结果）。"""
        return self._impl.push(pcm_bytes)

    def flush(self) -> List[dict]:
        """结束 session：返回 final 帧（含 duration_ms）。"""
        return self._impl.flush()

    def close(self) -> None:
        try:
            self._impl.close()
        except Exception:
            pass


def new_session(prefer_torch: bool = True) -> Session:
    """创建一个新的识别会话（每 WebSocket 连接调一次）。

    prefer_torch=True 时优先尝试层 1；层 1 不可用自动退层 2。
    两层都不可用时抛 RuntimeError，由调用方在 WebSocket 错误帧里返回客户端。
    """
    if prefer_torch:
        try:
            impl = _TorchStreamingRecognizer()
            logger.info("WebSocket ASR: layer 1 (torch stream) 就绪")
            return Session(impl)
        except Exception:
            logger.info("WebSocket ASR: layer 1 不可用，尝试 layer 2...")

    try:
        impl = _SlideWindowRecognizer()
        logger.info("WebSocket ASR: layer 2 (exe slide) 就绪")
        return Session(impl)
    except Exception as e:
        logger.error(f"WebSocket ASR: 两层都不可用 —— {e}")
        raise RuntimeError(f"流式 ASR 不可用: {e}") from e

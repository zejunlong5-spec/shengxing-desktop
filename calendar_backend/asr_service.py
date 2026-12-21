"""语音识别统一入口：按配置选择 whisper / vosk / aliyun，主后端失败回退 vosk。

在线通道（ASR_CLOUD=zhipu）带熔断器：连续失败达阈值后进入冷却，冷却期内跳过云通道
直接走本地，避免断网/云故障时每次识别都先等云超时；冷却到期放一个探测请求，成功即
恢复，失败则冷却加倍（封顶），联网恢复后自动切回。
"""

import os
import threading
import time

from loguru import logger

from config import (
    ASR_BACKEND,
    ASR_CLOUD_CIRCUIT_BREAKER,
    ASR_CLOUD_COOLDOWN_SEC,
    ASR_CLOUD_FAILURE_THRESHOLD,
    ASR_CLOUD_MAX_COOLDOWN_SEC,
)

BACKEND = ASR_BACKEND


def _load_backend(name: str):
    if name == "whisper":
        from whisper_asr import recognize_audio
        return recognize_audio
    if name == "aliyun":
        from cloud_asr import recognize_audio
        return recognize_audio
    if name == "funasr":
        from funasr_asr import recognize_audio
        return recognize_audio
    if name == "sherpa":
        from local_asr import recognize_audio
        return recognize_audio
    # 默认 sherpa/vosk
    from local_asr import recognize_audio
    return recognize_audio


_PRIMARY = _load_backend(ASR_BACKEND)
# 仅在主后端不是 vosk 时准备兜底，避免 aliyun/whisper 互相回退死循环
_FALLBACK = _load_backend("vosk") if ASR_BACKEND != "vosk" else None

# 可选在线优先通道：ASR_CLOUD=zhipu。未开启时行为与原来完全一致。
_CLOUD = None
_CLOUD_NAME = (os.getenv("ASR_CLOUD", "") or "").strip().lower()
if _CLOUD_NAME == "zhipu":
    try:
        from zhipu_asr import recognize_audio as _CLOUD
    except Exception as _exc:  # pragma: no cover - 仅缺依赖/配置时
        logger.warning(f"智谱 ASR 初始化失败，继续使用本地: {_exc}")


class _CloudCircuitBreaker:
    """云 ASR 通道熔断器：closed(正常) → open(熔断，跳过云) → half-open(探测)。

    - 仅云通道抛异常（断网/超时/HTTP 错误）计为失败；空文本（静音等）不熔断。
    - 失败次数达 threshold 进入 open，冷却期内 allow() 返回 False（跳过云）。
    - 冷却到期 allow() 返回 True（放一个探测）：成功→closed 并复位；失败→open 且冷却加倍。
    """

    def __init__(self, enabled: bool, threshold: int, cooldown_sec: float, max_cooldown_sec: float):
        self._enabled = bool(enabled)
        self._threshold = max(1, int(threshold))
        self._base_cooldown = float(cooldown_sec)
        self._max = float(max_cooldown_sec)
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._cooldown = self._base_cooldown

    def allow(self) -> bool:
        if not self._enabled:
            return True
        with self._lock:
            if self._failures < self._threshold:
                return True
            # open：冷却到期则放一个探测请求（half-open）
            return time.monotonic() - self._opened_at >= self._cooldown

    def record_success(self):
        if not self._enabled:
            return
        with self._lock:
            self._failures = 0
            self._opened_at = 0.0
            self._cooldown = self._base_cooldown

    def record_failure(self):
        if not self._enabled:
            return
        with self._lock:
            self._failures += 1
            if self._failures >= self._threshold:
                # 首次触达阈值用基础冷却；后续失败加倍（封顶）
                if self._failures == self._threshold:
                    self._cooldown = self._base_cooldown
                else:
                    self._cooldown = min(self._cooldown * 2, self._max)
                self._opened_at = time.monotonic()

    def state(self) -> dict:
        with self._lock:
            now = time.monotonic()
            if self._failures < self._threshold:
                st, remaining = "closed", 0.0
            else:
                remaining = max(0.0, self._cooldown - (now - self._opened_at))
                st = "open" if remaining > 0 else "half-open"
            return {
                "enabled": self._enabled,
                "state": st,
                "failures": self._failures,
                "threshold": self._threshold,
                "cooldown_sec": round(self._cooldown, 2),
                "remaining_sec": round(remaining, 2),
                "max_cooldown_sec": self._max,
            }


_cloud_breaker = _CloudCircuitBreaker(
    enabled=ASR_CLOUD_CIRCUIT_BREAKER and _CLOUD is not None,
    threshold=ASR_CLOUD_FAILURE_THRESHOLD,
    cooldown_sec=ASR_CLOUD_COOLDOWN_SEC,
    max_cooldown_sec=ASR_CLOUD_MAX_COOLDOWN_SEC,
)


def get_asr_pipeline_status() -> dict:
    """供状态接口查询：在线通道、主后端、兜底、熔断器与本地模型池状态。"""
    whisper_pool = None
    if ASR_BACKEND == "whisper":
        try:
            import whisper_asr
            whisper_pool = whisper_asr.get_model_pool_status()
        except Exception:
            pass
    return {
        "cloud": _CLOUD_NAME or None,
        "cloud_enabled": _CLOUD is not None,
        "primary": ASR_BACKEND,
        "fallback": "vosk" if _FALLBACK is not None else None,
        "breaker": _cloud_breaker.state(),
        "whisper_pool": whisper_pool,
    }


def _reject_non_command(result):
    """所有 ASR 后端的最终出口：纯唤醒词/重复幻觉不得进入 NLP。"""
    text = (getattr(result, "text", "") or "").strip()
    if not text:
        return result
    # 复用 whisper 的纯文本规则；延迟导入避免 cloud/vosk 启动时加载 numpy 模型链路。
    from whisper_asr import (
        _is_degenerate_repetition,
        _is_invalid_short_asr_text,
        _is_repeated_wake_or_short,
    )
    if not (
        _is_invalid_short_asr_text(text)
        or _is_repeated_wake_or_short(text)
        or _is_degenerate_repetition(text)
    ):
        return result
    from cloud_asr import AsrResult
    logger.info(f"ASR 最终结果无有效指令，已丢弃: {text!r}")
    return AsrResult(text="", confidence=0.0, raw_text=text)


_CLOUD_MAX_RETRIES = int(os.getenv("ASR_CLOUD_MAX_RETRIES", "2"))


def recognize_audio(audio_bytes: bytes):
    """在线通道（可选，带熔断 + 超时重试）→ 主后端 → vosk；任一步无有效文本都继续降级。"""
    if _CLOUD is not None and _cloud_breaker.allow():
        last_exc = None
        for attempt in range(1, _CLOUD_MAX_RETRIES + 1):
            try:
                cloud_result = _reject_non_command(_CLOUD(audio_bytes))
                if (getattr(cloud_result, "text", "") or "").strip():
                    _cloud_breaker.record_success()
                    return cloud_result
                logger.info(f"在线 ASR 无有效文本（第 {attempt} 次），继续/回退本地")
            except Exception as e:
                last_exc = e
                logger.warning(f"在线 ASR 第 {attempt}/{_CLOUD_MAX_RETRIES} 次失败: {type(e).__name__}: {e}")
                if attempt < _CLOUD_MAX_RETRIES:
                    time.sleep(1)  # 重试间隔 1s
            else:
                # 云通道无异常即视为存活，复位连续失败计数（含空文本/静音场景），利于联网后快速恢复
                _cloud_breaker.record_success()
                break
        else:
            # 重试全耗尽
            _cloud_breaker.record_failure()
            st = _cloud_breaker.state()
            extra = f"（已熔断，{st['remaining_sec']:.0f}s 内直接走本地）" if st["state"] == "open" else ""
            logger.warning(f"在线 ASR 重试 {_CLOUD_MAX_RETRIES} 次耗尽，回退本地识别: {last_exc}{extra}")
    elif _CLOUD is not None:
        logger.debug("在线 ASR 熔断中，跳过云通道，直接本地识别")
    try:
        result = _PRIMARY(audio_bytes)
    except Exception as e:
        if _FALLBACK is not None:
            logger.warning(f"{ASR_BACKEND} ASR 失败，回退 vosk: {e}")
            result = _FALLBACK(audio_bytes)
        else:
            raise
    return _reject_non_command(result)

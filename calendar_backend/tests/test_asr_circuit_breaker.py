"""asr_service 云通道熔断器单元测试（不加载模型、不联网）。"""
import time

import pytest
from unittest.mock import MagicMock

import asr_service
from asr_service import _CloudCircuitBreaker
from cloud_asr import AsrResult


def _ok(text="你好"):
    return AsrResult(text=text, confidence=0.9, raw_text=text)


def _expire_cooldown(br):
    """显式把打开时间前移，避免依赖 Windows sleep 调度精度。"""
    with br._lock:
        br._opened_at -= br._cooldown + 1.0


@pytest.fixture
def pipeline(monkeypatch):
    """用假后端替换真实模型/网络，并注入一个短冷却熔断器便于测试。"""
    cloud = MagicMock()
    primary = MagicMock(return_value=_ok("本地"))
    fallback = MagicMock(return_value=_ok("兜底"))
    monkeypatch.setattr(asr_service, "_CLOUD", cloud)
    monkeypatch.setattr(asr_service, "_PRIMARY", primary)
    monkeypatch.setattr(asr_service, "_FALLBACK", fallback)
    br = _CloudCircuitBreaker(True, threshold=3, cooldown_sec=0.05, max_cooldown_sec=0.2)
    monkeypatch.setattr(asr_service, "_cloud_breaker", br)
    return {"cloud": cloud, "primary": primary, "fallback": fallback, "breaker": br}


# ── 熔断器类本身 ──────────────────────────────────────────────────
def test_breaker_disabled_always_allows():
    br = _CloudCircuitBreaker(False, 1, 0.05, 0.2)
    assert br.allow() is True
    br.record_failure()
    assert br.allow() is True
    assert br.state()["state"] == "closed"


def test_breaker_state_closed_then_open():
    br = _CloudCircuitBreaker(True, 2, 0.05, 0.2)
    assert br.state()["state"] == "closed"
    br.record_failure()
    assert br.state()["state"] == "closed"  # 未达阈值
    br.record_failure()
    assert br.state()["state"] == "open"
    assert br.allow() is False
    assert br.state()["remaining_sec"] > 0


def test_breaker_success_resets():
    br = _CloudCircuitBreaker(True, 2, 0.05, 0.2)
    br.record_failure()
    br.record_failure()
    assert br.state()["state"] == "open"
    br.record_success()
    st = br.state()
    assert st["state"] == "closed"
    assert st["failures"] == 0
    assert st["cooldown_sec"] == pytest.approx(0.05)  # 复位到基础冷却


def test_breaker_cooldown_backoff_capped():
    br = _CloudCircuitBreaker(True, 1, 0.05, 0.15)
    br.record_failure()  # 首次 open，冷却 0.05
    assert br.state()["cooldown_sec"] == pytest.approx(0.05)
    _expire_cooldown(br)
    br.record_failure()  # 探测失败，冷却加倍 0.1
    assert br.state()["cooldown_sec"] == pytest.approx(0.1)
    _expire_cooldown(br)
    br.record_failure()  # 再加倍到 0.2，但封顶 0.15
    assert br.state()["cooldown_sec"] == pytest.approx(0.15)


# ── recognize_audio 集成行为 ──────────────────────────────────────
def test_closed_uses_cloud_no_fallback(pipeline):
    pipeline["cloud"].return_value = _ok("云端")
    res = asr_service.recognize_audio(b"x")
    assert res.text == "云端"
    assert pipeline["primary"].call_count == 0
    assert pipeline["breaker"].state()["state"] == "closed"


def test_three_exceptions_open_and_skip_cloud(pipeline):
    pipeline["cloud"].side_effect = RuntimeError("boom")
    for _ in range(3):
        asr_service.recognize_audio(b"x")
    assert pipeline["breaker"].state()["state"] == "open"
    # 熔断后：云不再被调用，直接走本地
    pipeline["cloud"].reset_mock()
    res = asr_service.recognize_audio(b"x")
    assert pipeline["cloud"].call_count == 0
    assert res.text == "本地"


def test_empty_text_does_not_trip_breaker(pipeline):
    pipeline["cloud"].return_value = _ok("")  # 静音：空文本、无异常
    for _ in range(5):
        asr_service.recognize_audio(b"x")
    assert pipeline["breaker"].state()["state"] == "closed"
    assert pipeline["primary"].call_count == 5  # 每次回退本地，但不熔断


def test_success_after_failures_resets(pipeline):
    pipeline["cloud"].side_effect = RuntimeError("boom")
    for _ in range(2):
        asr_service.recognize_audio(b"x")
    assert pipeline["breaker"].state()["failures"] == 2
    pipeline["cloud"].side_effect = None
    pipeline["cloud"].return_value = _ok("云端")
    asr_service.recognize_audio(b"x")
    assert pipeline["breaker"].state()["failures"] == 0
    assert pipeline["breaker"].state()["state"] == "closed"


def test_half_open_probe_success_closes(pipeline):
    pipeline["cloud"].side_effect = RuntimeError("boom")
    for _ in range(3):
        asr_service.recognize_audio(b"x")
    assert pipeline["breaker"].state()["state"] == "open"
    _expire_cooldown(pipeline["breaker"])  # 冷却到期 → half-open 探测
    pipeline["cloud"].side_effect = None
    pipeline["cloud"].return_value = _ok("恢复")
    res = asr_service.recognize_audio(b"x")
    assert res.text == "恢复"
    assert pipeline["breaker"].state()["state"] == "closed"
    assert pipeline["breaker"].state()["failures"] == 0


def test_half_open_probe_failure_backoff(pipeline):
    pipeline["cloud"].side_effect = RuntimeError("boom")
    for _ in range(3):
        asr_service.recognize_audio(b"x")
    _expire_cooldown(pipeline["breaker"])
    asr_service.recognize_audio(b"x")  # 探测仍失败
    st = pipeline["breaker"].state()
    assert st["state"] == "open"
    assert st["cooldown_sec"] == pytest.approx(0.1)  # 0.05 加倍


def test_primary_failure_falls_back_to_vosk(pipeline):
    pipeline["cloud"].return_value = _ok("")  # 云空文本 → 回退主后端
    pipeline["primary"].side_effect = RuntimeError("whisper down")
    res = asr_service.recognize_audio(b"x")
    assert res.text == "兜底"
    assert pipeline["fallback"].call_count == 1

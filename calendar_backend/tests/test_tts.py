"""TTS 三级降级（edge-tts → DashScope → SAPI）的边界回归。

全部用 monkeypatch 打桩：不联网、不加载声音设备、不出声。
覆盖的是最容易在重构中改坏、且线上真的踩过的分支：
无可发音内容、空音频、SAPI 只写 WAV 头、edge 熔断。
"""
import io
import wave

import pytest

import tts


def _wav_header_only() -> bytes:
    """SAPI 未发声时只写出 44 字节 WAV 头（0 帧）。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"")
    return buf.getvalue()


def _wav_with_frames(frames: int = 1600) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


# ── 1) 可发音内容判定 ────────────────────────────────────────────
def test_punctuation_only_has_no_speakable_content():
    assert tts._has_speakable_content("。！？…") is False
    assert tts._has_speakable_content("   ") is False
    assert tts._has_speakable_content("？") is False


def test_chinese_letter_digit_is_speakable():
    assert tts._has_speakable_content("好的") is True
    assert tts._has_speakable_content("abc") is True
    assert tts._has_speakable_content("三点") is True


# ── 2) WAV 时长解析（空音频判定依据）────────────────────────────
def test_wav_duration_returns_minus_one_for_non_wav():
    assert tts._wav_duration_ms(b"not a wav") == -1


def test_wav_duration_zero_for_header_only():
    assert tts._wav_duration_ms(_wav_header_only()) == 0


def test_wav_duration_positive_for_real_frames():
    # 1600 帧 @16k = 100ms
    assert tts._wav_duration_ms(_wav_with_frames(1600)) == 100


# ── 3) 超长文本截断不切断句子 ───────────────────────────────────
def test_short_text_is_not_truncated():
    text = "明天下午三点开会。"
    assert tts._truncate_for_tts(text) == text


def test_long_text_truncates_on_sentence_boundary():
    text = "第一句。" * 300          # 1200 字，全部以句号结尾
    out = tts._truncate_for_tts(text)
    assert 0 < len(out) <= tts._TTS_MAX_CHARS
    assert out.endswith("。")


# ── 4) 入口拦截：纯符号直接失败，不去等引擎 ──────────────────────
def test_synthesize_rejects_text_without_speakable_content():
    with pytest.raises(ValueError, match="没有可朗读的内容"):
        tts.synthesize("。！？…")


def test_synthesize_rejects_empty_text():
    with pytest.raises(ValueError, match="不能为空"):
        tts.synthesize("   ")


# ── 5) 三级降级：第一级成功即返回，不碰后两级 ────────────────────
def test_edge_success_short_circuits(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", lambda *a, **kw: b"mp3-bytes")

    def fail_sapi(*_a, **_kw):
        raise AssertionError("edge 成功时不应调用 SAPI")

    monkeypatch.setattr(tts, "_synthesize_sapi", fail_sapi)
    assert tts.synthesize("你好") == b"mp3-bytes"


# ── 6) 三级全失败 → 明确抛错（前端据此回退浏览器语音）────────────
def test_all_engines_failed_raises(monkeypatch):
    def edge_fail(*_a, **_kw):
        raise RuntimeError("edge down")

    monkeypatch.setattr(tts, "_synthesize_edge", edge_fail)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")   # 未配置 DashScope
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="无可用后端"):
        tts.synthesize("你好")


def test_sapi_header_only_audio_is_treated_as_failure(monkeypatch):
    """SAPI 只写出 WAV 头时必须算失败，否则前端会静默播放。"""
    def edge_fail(*_a, **_kw):
        raise RuntimeError("edge down")

    monkeypatch.setattr(tts, "_synthesize_edge", edge_fail)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *a, **kw: _wav_header_only())
    with pytest.raises(RuntimeError, match="无可用后端"):
        tts.synthesize("你好")


def test_sapi_valid_wav_is_returned(monkeypatch):
    def edge_fail(*_a, **_kw):
        raise RuntimeError("edge down")

    wav = _wav_with_frames(2000)   # >1024 字节，视为有效音频
    monkeypatch.setattr(tts, "_synthesize_edge", edge_fail)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *a, **kw: wav)
    assert tts.synthesize("你好") == wav


# ── 7) edge 熔断：冷却期内直接失败，不再逐句空等重试 ──────────────
def test_edge_circuit_open_skips_retry(monkeypatch):
    import time

    calls = []

    def spy_run_coro(coro):
        calls.append(1)
        raise AssertionError("熔断期间不应真正发起 edge 请求")

    monkeypatch.setattr(tts, "_run_coro", spy_run_coro)
    monkeypatch.setattr(tts, "_edge_circuit_open_until", time.monotonic() + 60)
    with pytest.raises(RuntimeError, match="熔断"):
        tts._synthesize_edge("你好", "zh-CN-XiaoxiaoNeural")
    assert calls == []


# ── 8) synthesize_safe 不抛异常 ─────────────────────────────────
def test_synthesize_safe_swallows_errors(monkeypatch):
    def edge_fail(*_a, **_kw):
        raise RuntimeError("edge down")

    monkeypatch.setattr(tts, "_synthesize_edge", edge_fail)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *a, **kw: None)
    assert tts.synthesize_safe("你好") is None

"""sherpa-onnx 离线神经 TTS（tts.synthesize 第 3 层兜底）单元测试。

验证：① 排在 SAPI 之前、只在 edge+DashScope 都失败后才上场；
② 离线失败/缺模型/长文本 都回退 SAPI，不改变既有链路；
③ WAV 封装正确（RIFF 头 + 采样率 + 帧数）。
"""
from __future__ import annotations

import io
import os
import sys
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pytest

import offline_tts
import tts


def _make_fake_tts(audio, calls=None):
    """假 OfflineTts：generate 返回带 samples/sample_rate 的对象或抛错。"""
    class _FakeTTS:
        def generate(self, text, sid=0, speed=1.0):
            if calls is not None:
                calls.append((text, sid, speed))
            if isinstance(audio, Exception):
                raise audio
            return audio

    return _FakeTTS()


class _Audio:
    def __init__(self, samples, sample_rate=24000):
        self.samples = samples
        self.sample_rate = sample_rate


def test_offline_tts_takes_fallback_before_sapi(monkeypatch):
    offline_bytes = b"RIFF" + b"o" * 2048
    calls = []

    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(
        tts, "_synthesize_edge",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("edge down")),
    )
    monkeypatch.setattr(
        tts, "_synthesize_sapi",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("离线 TTS 成功时不应再调 SAPI")),
    )
    monkeypatch.setattr(
        offline_tts, "synthesize_wav",
        lambda text, rate=1.0: (calls.append(text), offline_bytes)[1],
    )
    out = tts.synthesize("明天天气怎么样")
    assert out == offline_bytes
    assert calls == ["明天天气怎么样"]


def test_offline_tts_none_falls_back_to_sapi(monkeypatch):
    sapi_bytes = b"RIFF" + b"s" * 2048
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(
        tts, "_synthesize_edge",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("edge down")),
    )
    monkeypatch.setattr(offline_tts, "synthesize_wav", lambda text, rate=1.0: None)
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda text, rate=1.0: sapi_bytes)
    assert tts.synthesize("明天天气怎么样") == sapi_bytes


def test_offline_tts_exception_falls_back_to_sapi(monkeypatch):
    sapi_bytes = b"RIFF" + b"s" * 2048
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    monkeypatch.setattr(
        tts, "_synthesize_edge",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("edge down")),
    )

    def _boom(text, rate=1.0):
        raise RuntimeError("model boom")

    monkeypatch.setattr(offline_tts, "synthesize_wav", _boom)
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda text, rate=1.0: sapi_bytes)
    assert tts.synthesize("明天天气怎么样") == sapi_bytes


def test_offline_tts_long_text_skipped(monkeypatch):
    calls = []
    fake = _make_fake_tts(_Audio(np.zeros(2400, dtype=np.float32)), calls)
    monkeypatch.setattr(offline_tts, "_tts", fake)
    monkeypatch.setattr(offline_tts, "_init_failed", False)
    long_text = "很长的文本" * 40  # 200 字 > MAX_OFFLINE_TTS_CHARS(80)
    assert offline_tts.synthesize_wav(long_text) is None
    assert calls == []


def test_offline_tts_missing_model_returns_none(monkeypatch):
    monkeypatch.setattr(offline_tts, "_tts", None)
    monkeypatch.setattr(offline_tts, "_init_failed", False)
    monkeypatch.setattr(
        offline_tts, "MODEL_FILE", offline_tts.MODEL_DIR / "__not_exists__.onnx"
    )
    assert offline_tts.model_files_ok() is False
    assert offline_tts.synthesize_wav("你好") is None


def test_offline_tts_generate_error_returns_none(monkeypatch):
    fake = _make_fake_tts(RuntimeError("onnx boom"))
    monkeypatch.setattr(offline_tts, "_tts", fake)
    assert offline_tts.synthesize_wav("你好") is None


def test_offline_tts_empty_audio_returns_none(monkeypatch):
    fake = _make_fake_tts(_Audio(np.zeros(0, dtype=np.float32)))
    monkeypatch.setattr(offline_tts, "_tts", fake)
    assert offline_tts.synthesize_wav("你好") is None


def test_pcm_to_wav_header_and_frames():
    sr = 16000
    samples = np.linspace(-0.5, 0.5, sr, dtype=np.float32)
    wav = offline_tts._pcm_to_wav(samples, sr)
    assert wav[:4] == b"RIFF"
    with wave.open(io.BytesIO(wav), "rb") as w:
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getframerate() == sr
        assert w.getnframes() == sr
    assert len(wav) > 1024


def test_offline_tts_real_synthesis(monkeypatch):
    """真模型 + 真 sherpa_onnx：模型文件在时才跑（开发机/部署机都有）。"""
    if not offline_tts.model_files_ok():
        pytest.skip("模型未下载（仅随包分发），跳过真合成")
    monkeypatch.setattr(offline_tts, "_tts", None)
    monkeypatch.setattr(offline_tts, "_init_failed", False)
    t0 = __import__("time").time()
    wav = offline_tts.synthesize_wav("你好，我是小伴，明天天气晴。", rate=1.0)
    assert wav and wav[:4] == b"RIFF" and len(wav) > 8000
    with wave.open(io.BytesIO(wav), "rb") as w:
        assert w.getframerate() >= 16000
        assert w.getnframes() / w.getframerate() > 0.5  # 至少半秒语音
    print("真实离线 TTS 合成 %.2fs，%d bytes" % (__import__("time").time() - t0, len(wav)))
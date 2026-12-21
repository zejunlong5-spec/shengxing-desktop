"""Phase 5: 独立 Silero VAD 服务测试。

覆盖：引擎状态 / 静音不误报 / 短音频不拒绝 / WAV 字节解码 /
空音频 / 引擎异常与缺失时的优雅降级。
"""
import io
import wave

import numpy as np

import vad_service


def _wav_bytes(samples: np.ndarray, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_status_reports_silero_available():
    st = vad_service.get_vad_status()
    assert st["available"] is True
    assert "silero" in st["engine"].lower()
    assert st["sample_rate"] == 16000
    assert st["threshold"] > 0


def test_silence_not_detected_and_rejected():
    audio = np.zeros(16000 * 2, dtype=np.float32)
    res = vad_service.analyze_audio(audio)
    assert res["available"] is True
    assert res["detected"] is False
    assert res["speech_ms"] == 0
    assert res["segments"] == []
    # 2s >= 0.8s：长音频无人声应标记 rejected
    assert res["rejected"] is True


def test_short_silence_not_rejected():
    audio = np.zeros(int(16000 * 0.4), dtype=np.float32)
    res = vad_service.analyze_audio(audio)
    assert res["detected"] is False
    # 短音频不拒绝，避免极短指令被 VAD 误杀
    assert res["rejected"] is False


def test_analyze_bytes_wav_silence():
    wav = _wav_bytes(np.zeros(16000 * 2, dtype=np.float32))
    res = vad_service.analyze_bytes(wav)
    assert res["available"] is True
    assert res["detected"] is False
    assert res["audio_ms"] == 2000


def test_empty_audio_returns_error():
    res = vad_service.analyze_bytes(b"")
    assert res["detected"] is None
    assert res["error"] == "空音频"


def test_vad_engine_failure_degrades(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("vad boom")

    monkeypatch.setattr(vad_service, "_load_get_timestamps", lambda: boom)
    res = vad_service.analyze_audio(np.zeros(16000, dtype=np.float32))
    assert res["available"] is False
    assert res["detected"] is None
    assert "vad boom" in res["error"]


def test_vad_engine_missing_degrades(monkeypatch):
    monkeypatch.setattr(vad_service, "_load_get_timestamps", lambda: None)
    st = vad_service.get_vad_status()
    assert st["available"] is False
    res = vad_service.analyze_audio(np.zeros(16000, dtype=np.float32))
    assert res["available"] is False
    assert res["detected"] is None
    assert res["error"] == "Silero VAD 不可用"

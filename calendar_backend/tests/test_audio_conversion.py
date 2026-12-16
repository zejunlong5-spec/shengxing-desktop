"""WebM/WAV → PCM 转换回归：绝不能把压缩字节冒充 PCM 送去 VAD/Whisper。"""

import io
import struct
import subprocess
import wave

import pytest

import cloud_asr


def _wav_bytes(samples: int = 16000, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * samples)
    return buf.getvalue()


def test_16k_mono_wav_is_extracted_without_ffmpeg(monkeypatch):
    def fail_ffmpeg():
        raise AssertionError("16k WAV 不应查找 ffmpeg")

    monkeypatch.setattr(cloud_asr, "_find_ffmpeg", fail_ffmpeg)
    wav = _wav_bytes(samples=3200)
    pcm = cloud_asr._to_pcm(wav)
    assert pcm == b"\x00\x00" * 3200


def test_non_16k_wav_is_resampled_in_process_by_pyav(monkeypatch):
    """8kHz WAV 应通过 PyAV 转成 16k PCM，不应启动 ffmpeg。"""
    def fail_ffmpeg(*_a, **_kw):
        raise AssertionError("PyAV 成功时不应回退 ffmpeg")

    monkeypatch.setattr(cloud_asr, "_ffmpeg_to_pcm", fail_ffmpeg)
    wav = _wav_bytes(samples=8000, rate=8000)  # 1 秒
    pcm = cloud_asr._to_pcm(wav)
    assert isinstance(pcm, bytes)
    assert abs(len(pcm) - 32000) <= 64  # 16k*1s*2B，允许重采样边界少量帧


def test_missing_ffmpeg_raises_instead_of_returning_webm(monkeypatch):
    monkeypatch.setattr(cloud_asr, "_find_ffmpeg", lambda: None)
    webm = b"\x1aE\xdf\xa3fake-webm-opus-data"

    with pytest.raises(cloud_asr.AudioConversionError, match="未找到 ffmpeg"):
        cloud_asr._to_pcm(webm)


def test_ffmpeg_failure_does_not_return_compressed_bytes(monkeypatch):
    monkeypatch.setattr(cloud_asr, "_find_ffmpeg", lambda: "ffmpeg")
    failure = subprocess.CompletedProcess(
        args=["ffmpeg"], returncode=1, stdout=b"", stderr=b"invalid webm"
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: failure)

    with pytest.raises(cloud_asr.AudioConversionError, match="解码失败"):
        cloud_asr._to_pcm(b"\x1aE\xdf\xa3broken")


def test_ffmpeg_success_returns_raw_pcm(monkeypatch):
    monkeypatch.setattr(cloud_asr, "_find_ffmpeg", lambda: "ffmpeg")
    expected = struct.pack("<h", 1234) * 160
    success = subprocess.CompletedProcess(
        args=["ffmpeg"], returncode=0, stdout=expected, stderr=b""
    )
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs["input"]
        return success

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert cloud_asr._to_pcm(b"webm-bytes") == expected
    assert captured["input"] == b"webm-bytes"
    assert "pcm_s16le" in captured["cmd"]
    assert "16000" in captured["cmd"]

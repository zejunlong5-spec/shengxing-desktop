"""千问 Qwen3-ASR-Flash 在线通道：请求体、响应解析、错误处理。"""

import pytest

import qwen_asr
from cloud_asr import AsrResult


class _Resp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


class _Session:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.resp


def _patch_common(monkeypatch, session):
    monkeypatch.setenv("QWEN_API_KEY", "sk-test")
    monkeypatch.setattr(qwen_asr, "_to_pcm", lambda _b: b"\x00\x00" * 1600)
    monkeypatch.setattr(qwen_asr, "_get_session", lambda: session)


def test_qwen_asr_posts_inline_audio_and_parses_text(monkeypatch):
    resp = _Resp(200, {"choices": [{"message": {"content": "你搞么子？为么斯不克乌滴过早？"}}]})
    sess = _Session(resp)
    _patch_common(monkeypatch, sess)
    result = qwen_asr.recognize_audio(b"wav")
    assert result.text == "你搞么子？为么斯不克乌滴过早？"
    assert result.confidence == 0.9
    assert len(sess.calls) == 1
    url, kwargs = sess.calls[0]
    assert url == qwen_asr._ENDPOINT
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test"
    body = kwargs["json"]
    assert body["model"] == qwen_asr._MODEL
    assert body["asr_options"]["enable_itn"] is True
    content = body["messages"][0]["content"][0]
    assert content["type"] == "input_audio"
    assert content["input_audio"]["data"].startswith("data:audio/wav;base64,")


def test_qwen_asr_http_error_raises_readable(monkeypatch):
    resp = _Resp(429, {"error": {"code": "Throttling", "message": "rate limit"}})
    _patch_common(monkeypatch, _Session(resp))
    with pytest.raises(RuntimeError) as ei:
        qwen_asr.recognize_audio(b"wav")
    assert "HTTP 429" in str(ei.value)
    assert "Throttling" in str(ei.value)


def test_qwen_asr_network_error_raises(monkeypatch):
    import requests as _requests

    class _Bad:
        def post(self, *a, **k):
            raise _requests.ConnectionError("offline")

    _patch_common(monkeypatch, _Bad())
    with pytest.raises(RuntimeError) as ei:
        qwen_asr.recognize_audio(b"wav")
    assert "网络错误" in str(ei.value)


def test_qwen_asr_missing_key_raises(monkeypatch):
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    with pytest.raises(EnvironmentError):
        qwen_asr.recognize_audio(b"wav")


def test_qwen_asr_empty_text(monkeypatch):
    resp = _Resp(200, {"choices": [{"message": {"content": ""}}]})
    _patch_common(monkeypatch, _Session(resp))
    r = qwen_asr.recognize_audio(b"wav")
    assert r == AsrResult(text="", confidence=0.0, raw_text="")
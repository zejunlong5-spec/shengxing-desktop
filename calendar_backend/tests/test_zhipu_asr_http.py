"""智谱 ASR requests 连接池改造后的响应/错误契约（不联网）。"""
import pytest
import requests

import zhipu_asr


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"text": "明天八点开会"}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exc:
            raise self.exc
        return self.response


@pytest.fixture
def pcm16k(monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "test-secret-key")
    monkeypatch.setattr(zhipu_asr, "_to_pcm", lambda _b: b"\x00\x00" * 1600)
    return b"fake"


def test_success_returns_text(pcm16k, monkeypatch):
    sess = FakeSession(response=FakeResponse(200, {"text": "明天八点开会"}))
    monkeypatch.setattr(zhipu_asr, "_get_session", lambda: sess)
    result = zhipu_asr.recognize_audio(b"x")
    assert result.text == "明天八点开会"
    assert result.confidence == 0.9
    assert len(sess.calls) == 1
    url, kwargs = sess.calls[0]
    assert "Authorization" in kwargs["headers"]
    assert kwargs["timeout"] == zhipu_asr._TIMEOUT


def test_http_400_raises_runtime_with_code(pcm16k, monkeypatch):
    payload = {"error": {"code": "1210", "message": "bad audio"}}
    sess = FakeSession(response=FakeResponse(400, payload))
    monkeypatch.setattr(zhipu_asr, "_get_session", lambda: sess)
    with pytest.raises(RuntimeError, match="HTTP 400.*1210.*bad audio"):
        zhipu_asr.recognize_audio(b"x")


def test_network_error_raises_runtime_without_key(pcm16k, monkeypatch):
    sess = FakeSession(exc=requests.ConnectionError("boom"))
    monkeypatch.setattr(zhipu_asr, "_get_session", lambda: sess)
    with pytest.raises(RuntimeError, match="网络错误: ConnectionError") as ei:
        zhipu_asr.recognize_audio(b"x")
    assert "test-secret-key" not in str(ei.value)


def test_non_json_success_raises_runtime(pcm16k, monkeypatch):
    sess = FakeSession(response=FakeResponse(200, ValueError("not json")))
    monkeypatch.setattr(zhipu_asr, "_get_session", lambda: sess)
    with pytest.raises(RuntimeError, match="非 JSON"):
        zhipu_asr.recognize_audio(b"x")

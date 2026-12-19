"""TTS 三级降级边界与超长文本截断回归。

全部后端都在测试内替换成假实现，不联网、不出声：
edge-tts → DashScope → SAPI，任一级失败都继续降级，全部失败才抛错。
"""

import base64

import pytest

import tts


@pytest.fixture(autouse=True)
def _reset_edge_circuit(monkeypatch):
    """每个用例前关闭 edge 熔断，避免用例间相互影响。"""
    monkeypatch.setattr(tts, "_edge_circuit_open_until", 0.0)


def _boom(*_args, **_kwargs):
    raise RuntimeError("edge 不可用")


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class _FakeClient:
    """模拟 httpx.Client 的上下文管理器与 post。"""

    def __init__(self, response):
        self.response = response
        self.posted = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, url, json=None, headers=None):
        self.posted.append({"url": url, "json": json, "headers": headers})
        return self.response

    def get(self, url):
        raise AssertionError(f"不应走音频 URL 下载分支: {url}")


def test_edge_success_does_not_touch_fallback(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", lambda *_a: b"edge-audio")
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "test-key")

    def _sapi(*_a, **_kw):
        raise AssertionError("edge 成功时不应调用 SAPI")

    monkeypatch.setattr(tts, "_synthesize_sapi", _sapi)

    assert tts.synthesize("明天下午三点提醒我开会") == b"edge-audio"


def test_edge_failure_falls_back_to_dashscope(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", _boom)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "test-key")
    payload = {
        "output": {
            "audio": {"data": base64.b64encode(b"dashscope-audio").decode()}
        }
    }
    fake_client = _FakeClient(_FakeResponse(200, payload))
    monkeypatch.setattr(tts.httpx, "Client", lambda *_a, **_kw: fake_client)
    monkeypatch.setattr(
        tts, "_synthesize_sapi",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AssertionError("DashScope 成功时不应调用 SAPI")
        ),
    )

    assert tts.synthesize("明天下午三点提醒我开会") == b"dashscope-audio"
    assert fake_client.posted and fake_client.posted[0]["json"]["input"]["text"]


def test_dashscope_failure_falls_back_to_sapi(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", _boom)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "test-key")
    fake_client = _FakeClient(_FakeResponse(500, {"message": "quota"}))
    monkeypatch.setattr(tts.httpx, "Client", lambda *_a, **_kw: fake_client)
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *_a, **_kw: b"W" * 2048)

    assert tts.synthesize("明天下午三点提醒我开会") == b"W" * 2048


def test_missing_dashscope_key_goes_straight_to_sapi(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", _boom)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")

    def _no_http(*_a, **_kw):
        raise AssertionError("未配置 Key 时不应创建 DashScope 请求")

    monkeypatch.setattr(tts.httpx, "Client", _no_http)
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *_a, **_kw: b"W" * 2048)

    assert tts.synthesize("明天下午三点提醒我开会") == b"W" * 2048


def test_all_backends_fail_raises(monkeypatch):
    monkeypatch.setattr(tts, "_synthesize_edge", _boom)
    monkeypatch.setattr(tts, "DASHSCOPE_API_KEY", "")
    # SAPI 只写出 WAV 头（约 46 字节）时视为失败
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *_a, **_kw: b"RIFF" + b"\x00" * 42)

    with pytest.raises(RuntimeError, match="无可用后端"):
        tts.synthesize("明天下午三点提醒我开会")


def test_long_text_truncates_at_sentence_end(monkeypatch):
    """超过 1200 字时应在句末回退，不能把最后一句话切断。"""
    s1 = "甲" * 398 + "。"
    s2 = "乙" * 398 + "。"
    s3 = "丙" * 298 + "。"
    s4 = "丁" * 398 + "！"
    text = s1 + s2 + s3 + s4
    captured = {}

    def _edge(payload, *_a):
        captured["text"] = payload
        return b"edge-audio"

    monkeypatch.setattr(tts, "_synthesize_edge", _edge)

    assert tts.synthesize(text) == b"edge-audio"
    sent = captured["text"]
    assert sent == s1 + s2 + s3
    assert len(sent) <= 1200
    assert sent.endswith("。")


def test_long_text_without_punctuation_hard_cuts(monkeypatch):
    """找不到句末标点时退回硬截断，长度不超过 1200。"""
    captured = {}

    def _edge(payload, *_a):
        captured["text"] = payload
        return b"edge-audio"

    monkeypatch.setattr(tts, "_synthesize_edge", _edge)

    assert tts.synthesize("啊" * 1300) == b"edge-audio"
    assert len(captured["text"]) == 1200

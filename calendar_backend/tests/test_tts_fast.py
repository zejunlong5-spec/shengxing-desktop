"""TTS 快速本地播报（prefer_local）测试：识别类短句先走 SAPI 秒出声，失败再回原链路。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tts


def test_prefer_local_uses_sapi_first(monkeypatch):
    calls = []
    fake_wav = b"RIFF" + b"0" * 2048

    def _fake_sapi(text, rate=1.0):
        calls.append("sapi")
        return fake_wav

    def _edge_should_not_run(*a, **k):
        raise AssertionError("prefer_local 命中 SAPI 时不应再等 edge-tts")

    monkeypatch.setattr(tts, "_synthesize_sapi", _fake_sapi)
    monkeypatch.setattr(tts, "_synthesize_edge", _edge_should_not_run)
    out = tts.synthesize("二维码内容是：三号楼302室", prefer_local=True)
    assert out == fake_wav
    assert calls == ["sapi"]


def test_prefer_local_falls_back_to_edge_when_sapi_fails(monkeypatch):
    edge_bytes = b"ID3" + b"m" * 2048
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda text, rate=1.0: None)
    monkeypatch.setattr(tts, "_synthesize_edge", lambda *a, **k: edge_bytes)
    out = tts.synthesize("你微笑了", prefer_local=True)
    assert out == edge_bytes


def test_default_path_still_uses_edge_first(monkeypatch):
    edge_bytes = b"ID3" + b"e" * 2048
    monkeypatch.setattr(tts, "_synthesize_sapi", lambda *a, **k: (_ for _ in ()).throw(AssertionError("默认路径不应先调 SAPI")))
    monkeypatch.setattr(tts, "_synthesize_edge", lambda *a, **k: edge_bytes)
    out = tts.synthesize("今天有什么安排")
    assert out == edge_bytes
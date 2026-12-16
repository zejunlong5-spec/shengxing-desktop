"""结束短语专用语法：返回结构、置信度和旧调用兼容性。"""

import local_asr


def _fake_pcm(monkeypatch):
    monkeypatch.setattr(local_asr, "_get_partial_model", lambda: object())
    monkeypatch.setattr(local_asr, "_to_pcm", lambda _b: b"\x00\x00" * 1600)
    monkeypatch.setattr(local_asr, "webrtc_clean_pcm", lambda pcm: pcm)
    monkeypatch.setattr(local_asr, "_normalize_pcm", lambda pcm: pcm)


def test_recognize_partial_returns_stop_candidate_and_confidence(monkeypatch):
    _fake_pcm(monkeypatch)
    calls = []

    def fake_run(model, pcm, grammar=None):
        calls.append(grammar)
        if grammar is None:
            return {"text": "今天 妻子 说"}
        return {
            "text": "我 说 完 了",
            "result": [{"conf": 0.9}, {"conf": 1.0}, {"conf": 0.8}, {"conf": 0.94}],
        }

    monkeypatch.setattr(local_asr, "_run_partial_recognizer", fake_run)
    result = local_asr.recognize_partial(b"wav", with_stop_grammar=True)

    assert result["text"] == "今天妻子说"
    assert result["stop_text"] == "我说完了"
    assert result["stop_confidence"] == 0.91
    assert calls[0] is None
    assert any("我 说 完 了" in item for item in calls[1])


def test_recognize_partial_legacy_string_mode(monkeypatch):
    _fake_pcm(monkeypatch)
    monkeypatch.setattr(
        local_asr, "_run_partial_recognizer",
        lambda model, pcm, grammar=None: {"text": "今天 天气"},
    )
    assert local_asr.recognize_partial(b"wav") == "今天天气"


def test_empty_pcm_returns_empty_contract(monkeypatch):
    monkeypatch.setattr(local_asr, "_get_partial_model", lambda: object())
    monkeypatch.setattr(local_asr, "_to_pcm", lambda _b: b"")
    result = local_asr.recognize_partial(b"wav", with_stop_grammar=True)
    assert result == {"text": "", "stop_text": "", "stop_confidence": 0.0}

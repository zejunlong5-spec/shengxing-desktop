from __future__ import annotations

from types import SimpleNamespace

import nvda_bridge


class _Dll:
    def __init__(self, result=0, supports_cancel=True):
        self.speak_calls = []
        self.cancel_calls = 0
        if supports_cancel:
            self.nvdaController_cancelSpeech = self._cancel
        self.nvdaController_speakText = self._speak
        self.result = result

    def _cancel(self):
        self.cancel_calls += 1
        return self.result

    def _speak(self, text):
        self.speak_calls.append(text)
        return self.result


def test_cancel_speech_uses_controller_and_handles_unavailable(monkeypatch):
    dll = _Dll()
    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: dll)
    assert nvda_bridge.cancel_speech() is True
    assert dll.cancel_calls == 1

    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: None)
    assert nvda_bridge.cancel_speech() is False


def test_cancel_speech_without_export_or_on_error_is_safe(monkeypatch):
    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: _Dll(supports_cancel=False))
    assert nvda_bridge.cancel_speech() is False

    def broken():
        raise OSError("NVDA gone")

    dll = _Dll()
    dll.nvdaController_cancelSpeech = broken
    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: dll)
    assert nvda_bridge.cancel_speech() is False


def test_speak_still_cancels_previous_utterance_before_new_text(monkeypatch):
    dll = _Dll()
    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: dll)
    assert nvda_bridge.try_speak("你好") is True
    assert dll.cancel_calls == 1
    assert dll.speak_calls == ["你好"]


def test_stale_cancel_cannot_stop_new_owner_and_release_does_not_cancel(monkeypatch):
    dll = _Dll()
    monkeypatch.setattr(nvda_bridge, "_load_dll", lambda: dll)
    nvda_bridge._CURRENT_KEY = None

    assert nvda_bridge.try_speak("旧回复", "main", 1) is True
    assert nvda_bridge.try_speak("新回复", "pet", 2) is True
    cancels_before = dll.cancel_calls

    assert nvda_bridge.cancel_speech("main", 1) is False
    assert dll.cancel_calls == cancels_before
    assert nvda_bridge.release_speech("main", 1) is False
    assert nvda_bridge._CURRENT_KEY == ("pet", 2)

    assert nvda_bridge.release_speech("pet", 2) is True
    assert dll.cancel_calls == cancels_before
    assert nvda_bridge._CURRENT_KEY is None

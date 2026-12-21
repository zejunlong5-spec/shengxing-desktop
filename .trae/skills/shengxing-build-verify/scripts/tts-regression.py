#!/usr/bin/env python3
"""Offline TTS regressions: edge-tts retry/voice stability and empty-key guard.

Loads the real calendar_backend/tts.py and fakes only network boundaries.
Run with calendar_backend/.venv/Scripts/python.exe.
"""

import base64
import os
import sys
import traceback

BACKEND = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else r"D:\timeplay\TimePlay\calendar_backend"
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

import tts  # noqa: E402

passed = 0
failed = 0


def test(name, fn):
    global passed, failed
    try:
        # 每个假网络用例独立，前一个用例的失败不能打开后一个用例的熔断。
        tts._edge_circuit_open_until = 0.0
        fn()
        passed += 1
        print(f"PASS {name}")
    except Exception:
        failed += 1
        print(f"FAIL {name}")
        traceback.print_exc()


class FakeCommunicate:
    calls = []
    fail_remaining = 0
    fail_all = False

    def __init__(self, text, voice, rate="+0%"):
        self.text = text
        self.voice = voice
        self.rate = rate

    async def stream(self):
        type(self).calls.append(self.voice)
        if type(self).fail_all or type(self).fail_remaining > 0:
            if not type(self).fail_all:
                type(self).fail_remaining -= 1
            raise RuntimeError("close code 1006")
        yield {"type": "audio", "data": b"ID3-" + self.voice.encode("ascii")}


def reset_fake(fail_remaining=0, fail_all=False):
    FakeCommunicate.calls = []
    FakeCommunicate.fail_remaining = fail_remaining
    FakeCommunicate.fail_all = fail_all


def test_retry_keeps_selected_voice():
    reset_fake(fail_remaining=1)
    sleeps = []
    original = tts.edge_tts.Communicate
    original_sleep = tts.time.sleep
    try:
        tts.edge_tts.Communicate = FakeCommunicate
        tts.time.sleep = sleeps.append
        audio = tts._synthesize_edge("hello", "zh-CN-XiaoxiaoNeural", retries=3)
    finally:
        tts.edge_tts.Communicate = original
        tts.time.sleep = original_sleep
    assert audio.startswith(b"ID3-"), audio
    assert len(FakeCommunicate.calls) == 2, FakeCommunicate.calls
    assert FakeCommunicate.calls[0] == "zh-CN-XiaoxiaoNeural"
    assert FakeCommunicate.calls[1] == "zh-CN-XiaoxiaoNeural", FakeCommunicate.calls
    assert len(sleeps) == 1 and 0.4 <= sleeps[0] < 0.7, sleeps


def test_all_attempts_fail_and_backoff():
    reset_fake(fail_all=True)
    sleeps = []
    original = tts.edge_tts.Communicate
    original_sleep = tts.time.sleep
    try:
        tts.edge_tts.Communicate = FakeCommunicate
        tts.time.sleep = sleeps.append
        try:
            tts._synthesize_edge("hello", "zh-CN-XiaoxiaoNeural", retries=3)
        except RuntimeError as e:
            assert "1006" in str(e)
        else:
            raise AssertionError("expected RuntimeError")
    finally:
        tts.edge_tts.Communicate = original
        tts.time.sleep = original_sleep
    assert len(FakeCommunicate.calls) == 3, FakeCommunicate.calls
    assert len(sleeps) == 2
    assert 0.4 <= sleeps[0] < 0.7 and 0.8 <= sleeps[1] < 1.1, sleeps


def test_empty_audio_is_retried():
    class EmptyOnce(FakeCommunicate):
        first = True

        async def stream(self):
            type(self).calls.append(self.voice)
            if type(self).first:
                type(self).first = False
                return
                yield  # pragma: no cover - makes this an async generator
            yield {"type": "audio", "data": b"OK"}

    EmptyOnce.calls = []
    EmptyOnce.first = True
    original = tts.edge_tts.Communicate
    original_sleep = tts.time.sleep
    try:
        tts.edge_tts.Communicate = EmptyOnce
        tts.time.sleep = lambda _s: None
        audio = tts._synthesize_edge("hello", "zh-CN-XiaoxiaoNeural", retries=2)
    finally:
        tts.edge_tts.Communicate = original
        tts.time.sleep = original_sleep
    assert audio == b"OK", audio
    assert len(EmptyOnce.calls) == 2


def test_synthesize_uses_edge_voice_mapping():
    original = tts._synthesize_edge
    seen = {}

    def fake_edge(text, voice_id, rate_pct):
        seen.update(text=text, voice_id=voice_id, rate_pct=rate_pct)
        return b"EDGE-AUDIO"

    try:
        tts._synthesize_edge = fake_edge
        out = tts.synthesize("  test sentence  ", voice="Cherry", rate=1.2)
    finally:
        tts._synthesize_edge = original
    assert out == b"EDGE-AUDIO"
    assert seen["text"] == "test sentence"
    assert seen["voice_id"] == "zh-CN-XiaoxiaoNeural", seen
    assert seen["rate_pct"] == "+20%", seen


def test_empty_dashscope_key_skips_http():
    original_edge = tts._synthesize_edge
    original_sapi = tts._synthesize_sapi
    original_key = tts.DASHSCOPE_API_KEY
    original_client = tts.httpx.Client
    client_created = []

    def fail_edge(*_a, **_kw):
        raise RuntimeError("close code 1006")

    def forbidden_client(*_a, **_kw):
        client_created.append(True)
        raise AssertionError("httpx.Client must not be created with empty API key")

    try:
        tts._synthesize_edge = fail_edge
        # 离线单测不依赖 Windows SAPI；注入固定兜底音频验证调用顺序。
        tts._synthesize_sapi = lambda *_a, **_kw: b"SAPI-AUDIO-valid-wav" + (b"x" * 1100)
        tts.DASHSCOPE_API_KEY = ""
        tts.httpx.Client = forbidden_client
        out = tts.synthesize("hello")
        assert out.startswith(b"SAPI-AUDIO-valid-wav") and len(out) > 1024, len(out)
    finally:
        tts._synthesize_edge = original_edge
        tts._synthesize_sapi = original_sapi
        tts.DASHSCOPE_API_KEY = original_key
        tts.httpx.Client = original_client
    assert client_created == [], client_created


def test_dashscope_fallback_still_works_with_key():
    original_edge = tts._synthesize_edge
    original_key = tts.DASHSCOPE_API_KEY
    original_client = tts.httpx.Client
    captured = {}

    def fail_edge(*_a, **_kw):
        raise RuntimeError("edge down")

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"output": {"audio": {"data": base64.b64encode(b"DASH-AUDIO").decode()}}}

    class FakeClient:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["headers"] = headers
            return FakeResponse()

    try:
        tts._synthesize_edge = fail_edge
        tts.DASHSCOPE_API_KEY = "test-key"
        tts.httpx.Client = FakeClient
        out = tts.synthesize("hello", voice="Cherry")
    finally:
        tts._synthesize_edge = original_edge
        tts.DASHSCOPE_API_KEY = original_key
        tts.httpx.Client = original_client

    assert out == b"DASH-AUDIO", out
    assert captured["headers"]["Authorization"] == "Bearer test-key", captured


test("tts: retry succeeds without changing selected voice", test_retry_keeps_selected_voice)
test("tts: all 3 attempts fail with jittered backoff", test_all_attempts_fail_and_backoff)
test("tts: empty audio counts as failure and retries", test_empty_audio_is_retried)
test("tts: synthesize maps Cherry/rate to edge voice", test_synthesize_uses_edge_voice_mapping)
test("tts: empty DashScope key skips HTTP and reaches SAPI", test_empty_dashscope_key_skips_http)
test("tts: non-empty key still reaches DashScope fallback", test_dashscope_fallback_still_works_with_key)

if failed:
    print(f"\nTTS_RESULT=FAIL ({passed} passed, {failed} failed)")
    sys.exit(1)
print(f"\nTTS_RESULT=PASS ({passed} tests)")

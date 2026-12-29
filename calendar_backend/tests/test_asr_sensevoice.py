"""SenseVoice（funasr）主 ASR 通道与部分识别优先链路。"""

from cloud_asr import AsrResult
import asr_service
import config
import local_asr
import metrics


def test_default_asr_backend_is_funasr():
    assert config.ASR_BACKEND == "funasr"
    status = asr_service.get_asr_pipeline_status()
    assert status["primary"] == "funasr"
    assert status["fallback"] == "whisper"
    assert status["fallback2"] == "vosk"


def test_funasr_primary_success(monkeypatch):
    monkeypatch.setattr(asr_service, "_CLOUD", None)
    monkeypatch.setattr(
        asr_service, "_PRIMARY",
        lambda _b: AsrResult(text="明天下午三点提醒我开会。", confidence=0.8),
    )
    r = asr_service.recognize_audio(b"wav")
    assert r.text == "明天下午三点提醒我开会。"


def test_funasr_failure_falls_back_to_whisper(monkeypatch):
    monkeypatch.setattr(asr_service, "_CLOUD", None)

    def boom(_b):
        raise RuntimeError("exe missing")

    monkeypatch.setattr(asr_service, "_PRIMARY", boom)
    monkeypatch.setattr(
        asr_service, "_FALLBACK",
        lambda _b: AsrResult(text="帮我查一下后天去东莞的火车票。", confidence=0.72),
    )
    r = asr_service.recognize_audio(b"wav")
    assert r.text == "帮我查一下后天去东莞的火车票。"


def test_funasr_and_whisper_failure_falls_back_to_vosk(monkeypatch):
    monkeypatch.setattr(asr_service, "_CLOUD", None)

    def boom(_b):
        raise RuntimeError("fail")

    monkeypatch.setattr(asr_service, "_PRIMARY", boom)
    monkeypatch.setattr(asr_service, "_FALLBACK", boom)
    monkeypatch.setattr(
        asr_service, "_FALLBACK2",
        lambda _b: AsrResult(text="今天天气怎么样", confidence=0.7),
    )
    r = asr_service.recognize_audio(b"wav")
    assert r.text == "今天天气怎么样"


def test_partial_prefers_sensevoice(monkeypatch):
    monkeypatch.setattr(local_asr, "_sensevoice_partial", lambda _b: "明天下午三点提醒")
    called = {"vosk": False}
    monkeypatch.setattr(
        local_asr, "_run_partial_recognizer",
        lambda *a, **k: called.__setitem__("vosk", True) or {"text": "x"},
    )
    result = local_asr.recognize_partial(b"wav", with_stop_grammar=True)
    assert result == {"text": "明天下午三点提醒", "stop_text": "", "stop_confidence": 0.0}
    assert called["vosk"] is False


def test_partial_sensevoice_none_falls_back_to_vosk(monkeypatch):
    monkeypatch.setattr(local_asr, "_sensevoice_partial", lambda _b: None)
    monkeypatch.setattr(local_asr, "_get_partial_model", lambda: object())
    monkeypatch.setattr(local_asr, "_to_pcm", lambda _b: b"\x00\x00" * 1600)
    monkeypatch.setattr(local_asr, "webrtc_clean_pcm", lambda pcm: pcm)
    monkeypatch.setattr(local_asr, "_normalize_pcm", lambda pcm: pcm)
    monkeypatch.setattr(
        local_asr, "_run_partial_recognizer",
        lambda model, pcm, grammar=None: {"text": "今天 天气"} if grammar is None else {"text": ""},
    )
    assert local_asr.recognize_partial(b"wav") == "今天天气"


def test_metrics_asr_status_supports_funasr(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_BACKEND", "funasr")
    monkeypatch.setattr(metrics, "_funasr_configured", lambda: True)
    monkeypatch.setattr(metrics, "_asr_model_paths", lambda: (
        str(tmp_path / "no-vosk"), str(tmp_path / "no-whisper"), str(tmp_path / "no-medium"),
    ))
    assert metrics._asr_status() == ("funasr", True)
    monkeypatch.setattr(metrics, "_funasr_configured", lambda: False)
    assert metrics._asr_status() == ("funasr", False)


def test_caption_raw_keeps_short_words(monkeypatch):
    monkeypatch.setattr(asr_service, "_CLOUD", None)
    monkeypatch.setattr(
        asr_service, "_PRIMARY",
        lambda _b: AsrResult(text="天", confidence=0.9),
    )
    # 常规唤醒/指令通道过滤单个无意义汉字
    assert asr_service.recognize_audio(b"wav").text == ""
    # 实时字幕逐字转写保留真实口语
    r = asr_service.transcribe_caption(b"wav")
    assert r.text == "天"


def test_voice_asr_raw_route_does_not_rewrite_dialect(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    calls = {"metric": []}
    monkeypatch.setattr(voice_route, "record_voice_metric",
                        lambda kind, **kw: calls["metric"].append(kind))
    monkeypatch.setattr(
        voice_route, "transcribe_caption",
        lambda _b: AsrResult(text="你搞么子？为么斯不克乌滴过早？", confidence=0.9),
    )
    up = UploadFile(filename="caption.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr(up, raw=True))
    assert res["status"] == "ok"
    assert res["data"]["text"] == "你搞么子？为么斯不克乌滴过早？"  # 字幕保持原话
    assert calls["metric"] == ["caption_asr"]


def test_voice_asr_default_route_still_normalizes_dialect(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    monkeypatch.setattr(voice_route, "record_voice_metric", lambda *a, **k: None)
    monkeypatch.setattr(
        voice_route, "recognize_audio",
        lambda _b: AsrResult(text="你搞么子？", confidence=0.9),
    )
    up = UploadFile(filename="wake.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr(up, raw=False))
    assert res["status"] == "ok"
    assert "干什么" in res["data"]["text"]


def test_voice_asr_raw_vad_skips_pure_music(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route
    import vad_service

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    monkeypatch.setattr(vad_service, "analyze_bytes", lambda _b, **k: {
        "available": True, "detected": False, "rejected": True,
    })
    called = {"asr": 0}
    monkeypatch.setattr(voice_route, "transcribe_caption",
                        lambda _b: called.__setitem__("asr", 1) or AsrResult(text="嗯嗯嗯", confidence=0.5))
    monkeypatch.setattr(voice_route, "record_voice_metric", lambda *a, **k: None)
    up = UploadFile(filename="music.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr(up, raw=True))
    assert res["status"] == "ok"
    assert res["data"]["text"] == ""
    assert res["data"]["vad_skipped"] is True
    assert called["asr"] == 0


def test_voice_asr_partial_captions_vad_skips_pure_music(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route
    import local_asr
    import vad_service

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    monkeypatch.setattr(vad_service, "analyze_bytes", lambda _b, **k: {
        "available": True, "detected": False, "rejected": True,
    })
    called = {"partial": 0}
    monkeypatch.setattr(local_asr, "recognize_partial",
                        lambda *a, **k: called.__setitem__("partial", 1) or "嗯嗯嗯")
    up = UploadFile(filename="music.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr_partial(up, detect_stop=False, captions=True))
    assert res["status"] == "ok"
    assert res["data"]["text"] == ""
    assert called["partial"] == 0


def test_voice_asr_partial_without_captions_keeps_existing_behavior(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route
    import local_asr
    import vad_service

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    monkeypatch.setattr(vad_service, "analyze_bytes", lambda _b, **k: {
        "available": True, "detected": False, "rejected": True,
    })
    monkeypatch.setattr(local_asr, "recognize_partial", lambda *a, **k: "我说完了")
    up = UploadFile(filename="wake.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr_partial(up, detect_stop=True, captions=False))
    assert res["status"] == "ok"
    assert res["data"]["text"] == "我说完了"


def test_voice_asr_partial_captions_uses_cloud_fast_helper(monkeypatch):
    import asyncio
    import io
    from fastapi import UploadFile
    from routes import voice as voice_route
    import vad_service

    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 48
    monkeypatch.setattr(vad_service, "analyze_bytes", lambda _b, **k: {
        "available": True, "detected": True, "rejected": False,
    })
    seen = {}

    def fake_partial(_b):
        seen["call"] = True
        return AsrResult(text="明天下午三点提醒", confidence=0.9)

    monkeypatch.setattr(voice_route, "transcribe_caption_partial", fake_partial)
    up = UploadFile(filename="caption.wav", file=io.BytesIO(wav))
    res = asyncio.run(voice_route.voice_asr_partial(up, detect_stop=False, captions=True))
    assert res["status"] == "ok"
    assert res["data"]["text"] == "明天下午三点提醒"
    assert seen.get("call") is True


def test_caption_partial_prefers_cloud_then_falls_back_local(monkeypatch):
    seen = {"cloud": 0, "local": 0}
    monkeypatch.setattr(asr_service, "_CLOUD", lambda _b: seen.__setitem__("cloud", seen["cloud"] + 1) or AsrResult(text="明天下午三点", confidence=0.9))
    monkeypatch.setattr(asr_service, "_cloud_breaker", type("B", (), {"allow": lambda self: True, "record_success": lambda self: None, "record_failure": lambda self: None})())
    monkeypatch.setattr(local_asr, "recognize_partial", lambda _b: seen.__setitem__("local", seen["local"] + 1) or "本地")
    out = asr_service.transcribe_caption_partial(b"wav")
    assert out.text == "明天下午三点"
    assert seen == {"cloud": 1, "local": 0}

    def boom(_b):
        seen["cloud"] += 1
        raise RuntimeError("offline")
    monkeypatch.setattr(asr_service, "_CLOUD", boom)
    assert asr_service.transcribe_caption_partial(b"wav") == "本地"
    assert seen["cloud"] == 2 and seen["local"] == 1


def test_caption_partial_cloud_empty_does_not_fall_back_to_local(monkeypatch):
    seen = {"local": 0}
    monkeypatch.setattr(asr_service, "_CLOUD", lambda _b: AsrResult(text="", confidence=0.0))
    monkeypatch.setattr(asr_service, "_cloud_breaker", type("B", (), {"allow": lambda self: True, "record_success": lambda self: None, "record_failure": lambda self: None})())
    monkeypatch.setattr(local_asr, "recognize_partial",
                        lambda _b: seen.__setitem__("local", seen["local"] + 1) or "TheThe.")
    out = asr_service.transcribe_caption_partial(b"wav")
    assert (getattr(out, "text", out) or "").strip() == ""
    assert seen["local"] == 0


def test_caption_full_cloud_empty_does_not_fall_back_to_local(monkeypatch):
    seen = {"local": 0}
    monkeypatch.setattr(asr_service, "_CLOUD", lambda _b: AsrResult(text="", confidence=0.0))
    monkeypatch.setattr(asr_service, "_cloud_breaker", type("B", (), {"allow": lambda self: True, "record_success": lambda self: None, "record_failure": lambda self: None})())
    monkeypatch.setattr(asr_service, "_PRIMARY",
                        lambda _b: seen.__setitem__("local", seen["local"] + 1) or AsrResult(text="嗯嗯嗯", confidence=0.5))
    out = asr_service.transcribe_caption(b"wav")
    assert (out.text or "") == ""
    assert seen["local"] == 0


def test_caption_full_cloud_error_falls_back_local(monkeypatch):
    seen = {"local": 0}
    def boom(_b):
        raise RuntimeError("offline")
    monkeypatch.setattr(asr_service, "_CLOUD", boom)
    monkeypatch.setattr(asr_service, "_cloud_breaker", type("B", (), {"allow": lambda self: True, "record_success": lambda self: None, "record_failure": lambda self: None})())
    monkeypatch.setattr(asr_service, "_PRIMARY",
                        lambda _b: seen.__setitem__("local", seen["local"] + 1) or AsrResult(text="明天开会", confidence=0.8))
    out = asr_service.transcribe_caption(b"wav")
    assert out.text == "明天开会"
    assert seen["local"] == 1

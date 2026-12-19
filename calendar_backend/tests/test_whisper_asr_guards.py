"""whisper_asr 静音/幻觉防线单元测试（不加载真实模型、不访问网络）。"""
import sys
import types
import wave

import numpy as np
import pytest

import whisper_asr as wa

SR = 16000


def _wav_bytes(samples) -> bytes:
    pcm = np.clip(np.asarray(samples), -1.0, 1.0)
    pcm16 = (pcm * 32767).astype(np.int16)
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _tone(seconds=1.2, freq=220.0, amplitude=0.08):
    t = np.arange(int(SR * seconds)) / SR
    return amplitude * np.sin(2 * np.pi * freq * t)


class _Seg:
    def __init__(self, text, nsp=0.0, alp=-0.2):
        self.text = text
        self.no_speech_prob = nsp
        self.avg_logprob = alp


class _Info:
    language_probability = 0.99


class _SequenceModel:
    """每次 transcribe 返回下一组分段，用于验证原音频复核。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append({"audio": audio, **kwargs})
        segments = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return iter(segments), _Info()


class _FakeModel:
    def __init__(self, segments):
        self.segments = segments
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append({"audio": audio, **kwargs})
        return iter(self.segments), _Info()


@pytest.fixture
def fake_vad(monkeypatch):
    """默认让 VAD 认为整段都是语音；具体用例可覆盖 timestamps。"""
    calls = []

    def _install(timestamps=None, error=None):
        def fake_get(audio, sampling_rate=SR, **kwargs):
            calls.append({"len": len(audio), "kwargs": kwargs})
            if error:
                raise error
            if timestamps is not None:
                return timestamps
            return [{"start": 0, "end": len(audio)}]

        fake_mod = types.ModuleType("faster_whisper.vad")
        fake_mod.get_speech_timestamps = fake_get
        monkeypatch.setitem(sys.modules, "faster_whisper.vad", fake_mod)
        return calls

    return _install


def test_is_hallucination_thresholds():
    assert wa._is_hallucination("明天开会", no_speech_prob=0.0, avg_logprob=-0.2) is False
    # 高 nsp 直接拒绝（即使 avg_logprob 不低——这是线上假指令的实际特征）
    assert wa._is_hallucination("明天下午十点去北京开会。", no_speech_prob=0.87, avg_logprob=-0.73) is True
    # 可疑 nsp + 低 logprob 双重证据
    assert wa._is_hallucination("谢谢观看", no_speech_prob=0.45, avg_logprob=-1.1) is True
    # 只有 nsp 可疑但 logprob 不差：保留，避免误伤小声/口音
    assert wa._is_hallucination("明天开会", no_speech_prob=0.45, avg_logprob=-0.4) is False
    # 纯标点/符号
    assert wa._is_hallucination("﹔﹔﹔﹔", no_speech_prob=0.0, avg_logprob=-0.1) is True
    assert wa._is_hallucination("  。，！ ", no_speech_prob=0.0, avg_logprob=-0.1) is True
    assert wa._is_hallucination("", no_speech_prob=0.0, avg_logprob=-0.1) is True


def test_media_cta_hallucination_requires_context_evidence():
    cta = "请不吝点赞、订阅、转发、打赏支持明镜与点点栏目。"
    # 2026-12-13 真实 UAT 录音：nsp=0.4858、alp=-0.3472，旧规则漏放。
    assert wa._is_hallucination(cta, no_speech_prob=0.4858, avg_logprob=-0.3472) is True
    # 模型自信时不凭文本内容误杀，真实用户可能合法说出这段话。
    assert wa._is_hallucination(cta, no_speech_prob=0.1, avg_logprob=-0.3) is False
    # 正常的单点或双点媒体操作，尤其带明确指令词时，不加入黑名单。
    assert wa._is_hallucination("提醒我给主播打赏", no_speech_prob=0.48, avg_logprob=-0.3) is False
    assert wa._is_hallucination("提醒我点赞并转发", no_speech_prob=0.48, avg_logprob=-0.3) is False
    assert wa._is_hallucination("帮我订阅这个频道", no_speech_prob=0.48, avg_logprob=-0.3) is False
    # 缺少媒体标记时，至少三个不同动作才拒绝。
    assert wa._is_hallucination("点赞订阅转发", no_speech_prob=0.48, avg_logprob=-0.3) is True
    assert wa._is_hallucination("点赞订阅", no_speech_prob=0.48, avg_logprob=-0.3) is False


def test_long_no_speech_returns_empty_without_model(monkeypatch, fake_vad):
    audio = _tone(3.0, amplitude=0.001)
    fake_vad(timestamps=[])
    monkeypatch.setattr(wa, "_get_model", lambda: pytest.fail("无人声时不应加载模型"))

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == ""
    assert result.confidence == 0.0


def test_short_audio_not_rejected_by_empty_vad(monkeypatch, fake_vad):
    audio = _tone(0.5, amplitude=0.01)
    fake_vad(timestamps=[])
    model = _FakeModel([_Seg("开会", nsp=0.1, alp=-0.2)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "开会"
    assert len(model.calls) == 1
    # 短音频为保护其不被 VAD 误杀，跳过内置 VAD，直接送原音频
    assert model.calls[0]["vad_filter"] is False


def test_clear_speech_kept_and_confidence_from_kept(monkeypatch, fake_vad):
    audio = _tone(2.0)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    model = _FakeModel([
        _Seg("提醒我明天", nsp=0.02, alp=-0.2),
        _Seg("下午开会。", nsp=0.01, alp=-0.4),
    ])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "提醒我明天下午开会。"
    assert result.raw_text == result.text
    expected = float(np.exp((-0.2 + -0.4) / 2))
    assert result.confidence == pytest.approx(expected, abs=1e-5)
    # 模型外已裁剪，不再让 faster-whisper 重复跑 VAD
    assert model.calls[0]["vad_filter"] is False
    # 限制噪声死循环：单温度；2s 音频的动态上限为 2*10+12=32
    assert model.calls[0]["temperature"] == 0.0
    assert model.calls[0]["max_new_tokens"] == 32


def test_wake_word_repetition_rejected_even_with_high_confidence(monkeypatch, fake_vad):
    audio = _tone(5.5)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    model = _FakeModel([
        _Seg("小范﹑小范﹑小范﹑小范﹑小范﹑小范", nsp=0.05, alp=-0.2),
    ])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == ""
    assert result.confidence == 0.0


def test_default_hotwords_do_not_seed_full_executable_commands():
    # 完整动作短语会在模糊音频中被循环解码；实体词仍保留 QQ/录屏识别偏置。
    assert "QQ" in wa._DEFAULT_HOTWORDS
    assert "录屏" in wa._DEFAULT_HOTWORDS
    assert "打开QQ" not in wa._DEFAULT_HOTWORDS
    assert "打开微信" not in wa._DEFAULT_HOTWORDS
    assert "开始录屏" not in wa._DEFAULT_HOTWORDS
    assert "停止录屏" not in wa._DEFAULT_HOTWORDS


def test_repeated_short_clauses_and_normal_command_boundary():
    assert wa._is_repeated_wake_or_short("没机会哦，没机会哦。")
    assert wa._is_repeated_wake_or_short("小伴，小伴，小伴")
    assert not wa._is_repeated_wake_or_short("小伴帮我查明天武汉到北京的高铁")
    assert not wa._is_repeated_wake_or_short("提醒我明天开会，顺便查一下天气")
    assert not wa._is_repeated_wake_or_short("是的，是的")


def test_degenerate_repetition_rejected_as_hallucination():
    # 2026-12-16 真实弱音频：高置信度病态重复，原防线未拦截，被解析成超长日程标题。
    assert wa._is_degenerate_repetition(
        "本来就是 " * 30
    )
    assert wa._is_degenerate_repetition("早上 " * 25)
    assert wa._is_degenerate_repetition("日程、提醒 " * 15)
    assert wa._is_hallucination(
        "本来就是 本来就是 本来就是 本来就是 本来就是 本来就是 本来就是 本来就是",
        no_speech_prob=0.1, avg_logprob=-0.2,
    )
    # 正常长句/叠词不能误伤。
    assert not wa._is_degenerate_repetition("明天下午三点提醒我开会，然后查一下后天去北京的火车")
    assert not wa._is_degenerate_repetition("谢谢，好的好的，一点点慢慢说就行")
    assert not wa._is_repeated_wake_or_short("明天下午三点提醒我开会，然后查一下后天去北京的火车")


def test_invalid_symbols_and_orphan_single_chars_are_rejected():
    """真实事故：# 和「天，我说完了」不得进入 Agent。"""
    assert wa._is_invalid_short_asr_text("#")
    assert wa._is_invalid_short_asr_text("。。。")
    assert wa._is_invalid_short_asr_text("天，我说完了。")
    assert wa._is_invalid_short_asr_text(" 我输完了 ")
    assert wa._is_hallucination("#", no_speech_prob=0.1, avg_logprob=-0.2)

    # 确认/停止等短指令和正常内容必须保留；手动打字不经过此规则。
    for text in ("对", "是", "好", "确认", "停", "删", "查", "打开微信", "今天有什么安排"):
        assert not wa._is_invalid_short_asr_text(text), text
    assert not wa._is_invalid_short_asr_text("天太冷了，提醒我加衣服")
    assert not wa._is_invalid_short_asr_text("OK")
    assert not wa._is_invalid_short_asr_text("1")


def test_asr_service_final_outlet_covers_non_whisper_backends(monkeypatch):
    import asr_service
    from cloud_asr import AsrResult

    monkeypatch.setattr(asr_service, "_PRIMARY", lambda _bytes: AsrResult(
        text="小范﹑小范﹑小范", confidence=0.81, raw_text="小范﹑小范﹑小范"))
    result = asr_service.recognize_audio(b"fake")
    assert result.text == ""
    assert result.confidence == 0.0

    monkeypatch.setattr(asr_service, "_PRIMARY", lambda _bytes: AsrResult(
        text="#", confidence=0.9, raw_text="#"))
    assert asr_service.recognize_audio(b"fake").text == ""

    monkeypatch.setattr(asr_service, "_PRIMARY", lambda _bytes: AsrResult(
        text="天，我说完了。", confidence=0.9, raw_text="天，我说完了。"))
    assert asr_service.recognize_audio(b"fake").text == ""

    monkeypatch.setattr(asr_service, "_PRIMARY", lambda _bytes: AsrResult(
        text="确认", confidence=0.9, raw_text="确认"))
    assert asr_service.recognize_audio(b"fake").text == "确认"

    monkeypatch.setattr(asr_service, "_PRIMARY", lambda _bytes: AsrResult(
        text="今天有什么安排", confidence=0.9, raw_text="今天有什么安排"))
    assert asr_service.recognize_audio(b"fake").text == "今天有什么安排"


def test_cloud_asr_routing_success_failure_and_empty(monkeypatch):
    import asr_service
    from cloud_asr import AsrResult

    calls = []

    def local(_bytes):
        calls.append("local")
        return AsrResult(text="本地结果", confidence=0.6, raw_text="本地结果")

    monkeypatch.setattr(asr_service, "_PRIMARY", local)
    monkeypatch.setattr(asr_service, "_FALLBACK", None)

    monkeypatch.setattr(asr_service, "_CLOUD", lambda _b: AsrResult(
        text="帮我打开文件资源管理器", confidence=0.9, raw_text=""))
    assert asr_service.recognize_audio(b"x").text == "帮我打开文件资源管理器"
    assert calls == []

    def broken(_b):
        raise RuntimeError("network down")

    monkeypatch.setattr(asr_service, "_CLOUD", broken)
    assert asr_service.recognize_audio(b"x").text == "本地结果"
    assert calls == ["local"]

    monkeypatch.setattr(asr_service, "_CLOUD", lambda _b: AsrResult(
        text="", confidence=0.0, raw_text=""))
    assert asr_service.recognize_audio(b"x").text == "本地结果"
    assert calls == ["local", "local"]


def test_dynamic_decode_token_limit():
    assert wa._decode_token_limit(0.5) == 24   # 下限，保护极短指令
    assert wa._decode_token_limit(1.3) == 25   # 噪声无法再生成 128 个 token
    assert wa._decode_token_limit(5.0) == 62   # 正常 5s 指令实测仅 17–23 token
    assert wa._decode_token_limit(30.0) == 128  # 绝对上限
    old = wa._MAX_NEW_TOKENS
    try:
        wa._MAX_NEW_TOKENS = None
        assert wa._decode_token_limit(5.0) is None
    finally:
        wa._MAX_NEW_TOKENS = old


def test_noise_fake_command_rejected(monkeypatch, fake_vad):
    audio = _tone(3.0, amplitude=0.02)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    model = _FakeModel([_Seg("明天下午十点去北京开会。", nsp=0.87, alp=-0.73)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == ""
    assert result.confidence == 0.0


def test_mixed_segments_keep_only_valid(monkeypatch, fake_vad):
    audio = _tone(3.0)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    model = _FakeModel([
        _Seg("明天下午", nsp=0.1, alp=-0.25),
        _Seg("谢谢观看", nsp=0.7, alp=-0.8),
        _Seg("三点开会", nsp=0.2, alp=-0.3),
    ])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "明天下午三点开会"
    expected = float(np.exp((-0.25 + -0.3) / 2))
    assert result.confidence == pytest.approx(expected, abs=1e-5)


def test_vad_error_falls_back_to_original_audio(monkeypatch, fake_vad):
    audio = _tone(2.0)
    calls = fake_vad(error=RuntimeError("vad boom"))
    model = _FakeModel([_Seg("今天天气", nsp=0.1, alp=-0.2)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "今天天气"
    assert len(calls) == 1
    # VAD 失败时必须送原始长度，并回退到 faster-whisper 内置 VAD
    assert len(model.calls[0]["audio"]) == pytest.approx(len(audio))
    assert model.calls[0]["vad_filter"] is True


def test_trim_does_not_chain_distant_noise_segments(monkeypatch, fake_vad):
    audio = _tone(20.0)
    # 5 个 0.4s 的疑似语音碎段，每隔 3s 出现一次；不能把中间噪声一并保留
    timestamps = [
        {"start": int(SR * t), "end": int(SR * (t + 0.4))}
        for t in (1, 5, 9, 13, 17)
    ]
    fake_vad(timestamps=timestamps)
    model = _FakeModel([_Seg("", nsp=0.9, alp=-0.7)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    wa.recognize_audio(_wav_bytes(audio))

    sent = model.calls[0]["audio"]
    expected = 5 * int(SR * 0.4) + 4 * int(SR * 0.25)
    assert len(sent) == expected
    assert len(sent) < SR * 6


_OLD_PROMPT = "提醒我明天上午十点去北京开会。今天北京天气怎么样？"


def test_longest_common_substring_basic():
    assert wa._longest_common_substring("", "abc") == 0
    assert wa._longest_common_substring("abc", "") == 0
    assert wa._longest_common_substring("abcde", "xabcdy") == 4
    # seg5 复述与旧 prompt 共享连续「十点去北京开会」级别的长片段（≥7 字）
    assert wa._longest_common_substring("明天下午十点去北京开会", "提醒我明天上午十点去北京开会") >= 7


def test_is_prompt_echo_requires_suspicious_nsp():
    # 模型自信（nsp 低）：即便逐字照抄 prompt 也放行——真实指令可能恰好同词句
    assert wa._is_prompt_echo("提醒我明天上午十点去北京开会", _OLD_PROMPT, no_speech_prob=0.1) is False
    # nsp 可疑 + 共享 ≥6 字连续片段：判为复述
    assert wa._is_prompt_echo("明天下午十点去北京开会", _OLD_PROMPT, no_speech_prob=0.45) is True
    # nsp 可疑但只共享短词（<6 字，如「北京」）：不拦
    assert wa._is_prompt_echo("北京天气", _OLD_PROMPT, no_speech_prob=0.5) is False
    # 空文本/空 prompt
    assert wa._is_prompt_echo("", _OLD_PROMPT, no_speech_prob=0.5) is False
    assert wa._is_prompt_echo("你好", "", no_speech_prob=0.5) is False


def test_prompt_echo_segment_rejected_end_to_end(monkeypatch, fake_vad):
    """复现 PT10 噪声 seg5：听不清时模型复述旧 prompt，绕过幻觉过滤生成假日程。"""
    audio = _tone(3.0, amplitude=0.02)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    # 用旧 buggy prompt 种子；输出是其改写版，nsp=0.45 可疑但 alp=-0.4 不够低，
    # 旧逻辑会保留 → 生成「明天下午十点去北京开会」假日程。
    monkeypatch.setattr(wa, "WHISPER_INITIAL_PROMPT", _OLD_PROMPT)
    model = _FakeModel([_Seg("明天下午十点去北京开会。", nsp=0.45, alp=-0.4)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == ""
    assert result.confidence == 0.0


def test_real_command_not_blocked_by_echo_guard(monkeypatch, fake_vad):
    """模型自信时，即使用词与 prompt 重叠也放行，不误伤真实指令。"""
    audio = _tone(2.0)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    monkeypatch.setattr(wa, "WHISPER_INITIAL_PROMPT", _OLD_PROMPT)
    # nsp=0.1 自信，文本虽与 prompt 共享长片段，但应保留
    model = _FakeModel([_Seg("提醒我明天上午十点去北京开会。", nsp=0.1, alp=-0.3)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "提醒我明天上午十点去北京开会。"
    assert result.confidence > 0.0


def test_default_prompt_has_no_executable_instruction():
    """默认 prompt 必须是中性引导，不能是可被照抄执行的完整指令。"""
    p = wa._DEFAULT_INITIAL_PROMPT
    assert "去北京开会" not in p
    assert "提醒我明天" not in p
    # 仍保留领域词与标点引导
    assert any(w in p for w in ("日程", "天气", "导航"))


def test_raw_audio_rescue_recovers_vad_clipped_command(monkeypatch, fake_vad):
    audio = _tone(4.0)
    fake_vad(timestamps=[{"start": SR, "end": 3 * SR}])
    model = _SequenceModel([
        [_Seg("﹐﹐﹐﹐", nsp=0.73, alp=-0.78)],
        [_Seg("打开微信。", nsp=0.54, alp=-0.54)],
    ])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == "打开微信。"
    assert len(model.calls) == 2
    assert len(model.calls[0]["audio"]) == 2 * SR
    assert len(model.calls[1]["audio"]) == len(audio)
    assert model.calls[1]["vad_filter"] is False


def test_raw_audio_rescue_cannot_bypass_noise_guard(monkeypatch, fake_vad):
    audio = _tone(4.0, amplitude=0.02)
    fake_vad(timestamps=[{"start": SR, "end": 3 * SR}])
    model = _SequenceModel([
        [_Seg("订阅频道", nsp=0.8, alp=-0.4)],
        [_Seg("明天下午十点去北京开会", nsp=0.87, alp=-0.73)],
    ])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    result = wa.recognize_audio(_wav_bytes(audio))

    assert result.text == ""
    assert result.confidence == 0.0
    assert len(model.calls) == 2


def test_raw_audio_rescue_skipped_without_trim_or_for_long_audio(monkeypatch, fake_vad):
    audio = _tone(4.0)
    fake_vad(timestamps=[{"start": 0, "end": len(audio)}])
    model = _SequenceModel([[_Seg("﹐﹐﹐", nsp=0.8, alp=-0.2)]])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    assert wa.recognize_audio(_wav_bytes(audio)).text == ""
    assert len(model.calls) == 1

    long_audio = _tone(12.0)
    fake_vad(timestamps=[{"start": SR, "end": 9 * SR}])
    long_model = _SequenceModel([[_Seg("﹐﹐﹐", nsp=0.8, alp=-0.2)]])
    monkeypatch.setattr(wa, "_get_model", lambda: long_model)

    assert wa.recognize_audio(_wav_bytes(long_audio)).text == ""
    assert len(long_model.calls) == 1


def test_trim_removes_head_tail_and_inserts_gap(monkeypatch, fake_vad):
    audio = _tone(5.0)
    fake_vad(timestamps=[
        {"start": SR, "end": 2 * SR},
        {"start": 4 * SR, "end": 5 * SR},
    ])
    model = _FakeModel([_Seg("开会", nsp=0.1, alp=-0.2)])
    monkeypatch.setattr(wa, "_get_model", lambda: model)

    wa.recognize_audio(_wav_bytes(audio))

    sent = model.calls[0]["audio"]
    # 两段各 ~1s（含 pad 由 fake 给定），中间插入 0.25s 间隔
    expected = SR + int(SR * 0.25) + SR
    assert len(sent) == expected

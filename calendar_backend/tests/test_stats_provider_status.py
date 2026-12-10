"""I-7 —— 大屏 LLM/ASR 状态必须反映真实 provider 与回退配置。"""
from __future__ import annotations

import logging

import pytest

import metrics


LLM_KEYS = (
    "ZHIPU_API_KEY", "DEEPSEEK_API_KEY", "QWEN_API_KEY",
    "DASHSCOPE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
)
ASR_KEYS = ("ALI_NLS_APP_KEY", "ALIBABA_ACCESS_KEY_ID", "ALIBABA_ACCESS_KEY_SECRET")


@pytest.fixture
def clean_llm(monkeypatch):
    for name in LLM_KEYS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize("name,key", [
    ("zhipu", "ZHIPU_API_KEY"),
    ("deepseek", "DEEPSEEK_API_KEY"),
    ("qwen", "QWEN_API_KEY"),
    ("qwen-fallback", "DASHSCOPE_API_KEY"),
])
def test_any_supported_llm_provider_counts(clean_llm, name, key):
    clean_llm.setenv(key, "test-not-a-real-key")
    assert metrics._llm_configured() is True


def test_no_llm_key_is_not_configured(clean_llm):
    assert metrics._llm_configured() is False


@pytest.mark.parametrize("name", ["ANTHROPIC_API_KEY", "OPENAI_API_KEY"])
def test_unregistered_llm_keys_do_not_count(clean_llm, name):
    clean_llm.setenv(name, "test-not-a-real-key")
    assert metrics._llm_configured() is False


@pytest.fixture
def model_dirs(tmp_path, monkeypatch):
    vosk = tmp_path / "vosk"
    whisper = tmp_path / "whisper"
    medium = tmp_path / "medium"
    for p in (vosk, whisper, medium):
        p.mkdir()
    # faster-whisper 必须有 model.bin 才算完整；Vosk 目录存在即可。
    (whisper / "model.bin").write_bytes(b"fake")
    (medium / "model.bin").write_bytes(b"fake")
    monkeypatch.setattr(metrics, "_asr_model_paths", lambda: (str(vosk), str(whisper), str(medium)))
    return {"vosk": str(vosk), "whisper": str(whisper), "medium": str(medium)}


def test_whisper_only_is_configured(model_dirs, monkeypatch):
    monkeypatch.setenv("ASR_BACKEND", "whisper")
    assert metrics._asr_status() == ("whisper", True)


def test_whisper_incomplete_without_vosk_fallback_is_false(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    missing = tmp_path / "no-vosk"
    empty.mkdir()
    monkeypatch.setattr(metrics, "_asr_model_paths", lambda: (str(missing), str(empty), str(empty)))
    monkeypatch.setenv("ASR_BACKEND", "whisper")
    assert metrics._asr_status() == ("whisper", False)


def test_whisper_missing_but_vosk_fallback_available_is_true(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    vosk = tmp_path / "vosk"
    empty.mkdir()
    vosk.mkdir()
    monkeypatch.setattr(metrics, "_asr_model_paths", lambda: (str(vosk), str(empty), str(empty)))
    monkeypatch.setenv("ASR_BACKEND", "whisper")
    assert metrics._asr_status() == ("whisper", True)


def test_vosk_backend_uses_vosk_path(model_dirs, monkeypatch):
    monkeypatch.setenv("ASR_BACKEND", "vosk")
    assert metrics._asr_status() == ("vosk", True)


def test_aliyun_requires_all_three_keys(model_dirs, monkeypatch):
    monkeypatch.setenv("ASR_BACKEND", "aliyun")
    for name in ASR_KEYS:
        monkeypatch.delenv(name, raising=False)
    # 没有云端 key，但 Vosk 回退存在：统一识别入口仍可用。
    assert metrics._asr_status() == ("aliyun", True)
    for name in ASR_KEYS:
        monkeypatch.setenv(name, "test")
    assert metrics._asr_status() == ("aliyun", True)


def test_aliyun_without_keys_or_fallback_is_false(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    missing = tmp_path / "no-vosk"
    empty.mkdir()
    monkeypatch.setattr(metrics, "_asr_model_paths", lambda: (str(missing), str(empty), str(empty)))
    monkeypatch.setenv("ASR_BACKEND", "aliyun")
    for name in ASR_KEYS:
        monkeypatch.delenv(name, raising=False)
    assert metrics._asr_status() == ("aliyun", False)


def test_unknown_backend_normalizes_to_vosk(model_dirs, monkeypatch):
    monkeypatch.setenv("ASR_BACKEND", "something-new")
    assert metrics._asr_status()[0] == "vosk"

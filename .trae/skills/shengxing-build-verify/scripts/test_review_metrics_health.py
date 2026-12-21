"""Independent Review R1 / I7-I8 offline regressions.

Covers overview LLM/ASR capability detection and local-router health URL
redaction. All credentials are synthetic, all model paths point at temporary
directories, and no real LLM/ASR/router network request is made.

Run from calendar_backend with PYTHONUTF8=1:
    python -m pytest <this-file> tests/test_local_router_health.py -q
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest

_BACKEND = Path.cwd()
if not (_BACKEND / "metrics.py").is_file():
    _BACKEND = Path(
        os.environ.get("SHENGXING_BACKEND", r"D:\timeplay\TimePlay\calendar_backend")
    )
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# Import once so agent.llm's optional load_dotenv() runs before the fixture
# clears credentials; subsequent tests remain isolated from the real .env.
import agent.llm  # noqa: F401,E402
import agent.local_router as router  # noqa: E402
import config  # noqa: E402
import metrics  # noqa: E402

LLM_KEY_ENVS = (
    "ZHIPU_API_KEY",
    "DEEPSEEK_API_KEY",
    "QWEN_API_KEY",
    "DASHSCOPE_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
)
ALIYUN_KEY_ENVS = (
    "ALI_NLS_APP_KEY",
    "ALIBABA_ACCESS_KEY_ID",
    "ALIBABA_ACCESS_KEY_SECRET",
)
ROUTER_URL_ENV = "SHENGXING_LOCAL_ROUTER_URL"
SECRET_URL = "http://user:secret@127.0.0.1:1/v1?api_key=abc#f"
SAFE_URL = "http://127.0.0.1:1/v1"


@pytest.fixture(autouse=True)
def _isolated_config(monkeypatch, tmp_path):
    for name in LLM_KEY_ENVS + ALIYUN_KEY_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "zhipu")
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "missing-vosk"))
    monkeypatch.setenv("WHISPER_MODEL_PATH", str(tmp_path / "missing-whisper"))
    # Keep whisper_asr's preferred medium model out of the real backend tree.
    monkeypatch.setattr(config, "MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.delenv(ROUTER_URL_ENV, raising=False)
    router.reset_stats()
    router._reset_health_cache()
    yield
    router.reset_stats()
    router._reset_health_cache()


@pytest.fixture
def overview_db(monkeypatch):
    """Use an in-memory DB so get_overview_stats never touches production."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE events (event_date TEXT);
        CREATE TABLE voice_metrics (
            success INTEGER, latency_ms REAL, confidence REAL,
            method TEXT, intent TEXT, created_at TEXT
        );
        CREATE TABLE stations (id INTEGER);
        """
    )

    @contextmanager
    def fake_get_db():
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    monkeypatch.setattr(metrics, "get_db", fake_get_db)
    yield conn
    conn.close()


def _overview_system() -> dict:
    return metrics.get_overview_stats()["system"]


def _make_vosk(tmp_path: Path) -> Path:
    path = tmp_path / "vosk-model"
    path.mkdir()
    return path


def _make_whisper(tmp_path: Path) -> Path:
    path = tmp_path / "whisper-model"
    path.mkdir()
    (path / "model.bin").write_bytes(b"offline-placeholder")
    return path


# ---- I7: LLM providers ----


@pytest.mark.parametrize(
    ("env_name", "env_value"),
    [
        ("ZHIPU_API_KEY", "synthetic-zhipu-key"),
        ("DEEPSEEK_API_KEY", "synthetic-deepseek-key"),
        ("QWEN_API_KEY", "synthetic-qwen-key"),
        ("DASHSCOPE_API_KEY", "synthetic-dashscope-key"),
    ],
)
def test_overview_llm_configured_for_each_supported_key(
    monkeypatch, overview_db, env_name, env_value
):
    # Keep the selected provider on zhipu: any other registered provider with
    # a configured credential must still make the capability indicator true.
    monkeypatch.setenv(env_name, env_value)
    system = _overview_system()
    assert system["llm_configured"] is True


@pytest.mark.parametrize(
    "env_name", ["ANTHROPIC_API_KEY", "OPENAI_API_KEY"]
)
def test_overview_unregistered_llm_key_does_not_count(
    monkeypatch, overview_db, env_name
):
    # agent.llm._PROVIDERS 未接入这两家；孤立的环境变量不能虚报可用。
    monkeypatch.setenv(env_name, "synthetic-unregistered-key")
    assert _overview_system()["llm_configured"] is False


def test_overview_llm_not_configured_with_only_blank_keys(monkeypatch, overview_db):
    for name in LLM_KEY_ENVS:
        monkeypatch.setenv(name, "   ")
    assert _overview_system()["llm_configured"] is False


def test_overview_llm_not_configured_without_keys(overview_db):
    assert _overview_system()["llm_configured"] is False


# ---- I7: ASR backends and fallback ----


@pytest.mark.parametrize(
    ("backend", "whisper_exists", "vosk_exists", "expected"),
    [
        ("whisper", False, False, False),
        ("whisper", True, False, True),
        # asr_service falls back to Vosk when Whisper is unavailable.
        ("whisper", False, True, True),
        ("whisper", True, True, True),
        # Vosk is primary here; Whisper is not a reverse fallback.
        ("vosk", True, False, False),
        ("vosk", False, True, True),
        ("vosk", False, False, False),
    ],
)
def test_asr_status_whisper_vosk_combinations(
    monkeypatch,
    tmp_path,
    backend,
    whisper_exists,
    vosk_exists,
    expected,
):
    whisper_path = _make_whisper(tmp_path) if whisper_exists else tmp_path / "no-whisper"
    vosk_path = _make_vosk(tmp_path) if vosk_exists else tmp_path / "no-vosk"
    monkeypatch.setenv("ASR_BACKEND", backend)
    monkeypatch.setenv("WHISPER_MODEL_PATH", str(whisper_path))
    monkeypatch.setenv("VOSK_MODEL_PATH", str(vosk_path))

    actual_backend, configured = metrics._asr_status()
    assert actual_backend == backend
    assert configured is expected


def test_overview_reports_whisper_only_asr_ready(
    monkeypatch, tmp_path, overview_db
):
    whisper_path = _make_whisper(tmp_path)
    monkeypatch.setenv("ASR_BACKEND", "whisper")
    monkeypatch.setenv("WHISPER_MODEL_PATH", str(whisper_path))
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "no-vosk"))

    system = _overview_system()
    assert system["asr_backend"] == "whisper"
    assert system["asr_configured"] is True


def test_whisper_directory_without_model_bin_is_not_ready(
    monkeypatch, tmp_path
):
    incomplete = tmp_path / "incomplete-whisper"
    incomplete.mkdir()
    monkeypatch.setenv("ASR_BACKEND", "whisper")
    monkeypatch.setenv("WHISPER_MODEL_PATH", str(incomplete))
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "no-vosk"))
    assert metrics._asr_status() == ("whisper", False)


def test_aliyun_requires_all_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_BACKEND", "aliyun")
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "no-vosk"))
    for name in ALIYUN_KEY_ENVS:
        monkeypatch.setenv(name, "synthetic-" + name.lower())
    assert metrics._asr_status() == ("aliyun", True)

    # Remove one required item; with no Vosk fallback it is not configured.
    monkeypatch.delenv(ALIYUN_KEY_ENVS[1])
    assert metrics._asr_status() == ("aliyun", False)

    # A configured Vosk fallback still matches asr_service's actual behavior.
    _make_vosk(tmp_path)
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "vosk-model"))
    assert metrics._asr_status() == ("aliyun", True)


def test_unknown_asr_backend_follows_asr_service_vosk_path(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_BACKEND", "not-a-real-backend")
    monkeypatch.setenv("VOSK_MODEL_PATH", str(_make_vosk(tmp_path)))
    assert metrics._asr_status() == ("vosk", True)


# ---- I8: router health URL redaction ----


def test_sanitize_url_keeps_only_origin_and_path():
    safe = router.sanitize_url(SECRET_URL)
    assert safe == SAFE_URL
    parts = urlsplit(safe)
    assert parts.username is None
    assert parts.password is None
    assert parts.query == ""
    assert parts.fragment == ""
    for forbidden in ("user", "secret", "abc", "api_key", "#f"):
        assert forbidden not in safe


@pytest.mark.parametrize("value", [None, "", "   ", "not a url", SECRET_URL.split("://", 1)[1]])
def test_sanitize_url_missing_or_invalid_never_echoes_input(value):
    safe = router.sanitize_url(value)
    assert safe == ""
    if value:
        assert value not in safe


def test_disabled_health_route_redacts_url_and_preserves_fields(monkeypatch):
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "0")
    monkeypatch.setenv(ROUTER_URL_ENV, SECRET_URL)

    from routes.stats import local_router_health

    payload = local_router_health(refresh=1)
    data = payload["data"]
    assert data["enabled"] is False
    assert data["healthy"] is False
    assert data["url"] == SAFE_URL
    assert data["model"] == router._config_model()
    serialized = json.dumps(payload, ensure_ascii=False)
    for forbidden in ("user", "secret", "abc", "api_key", "#f"):
        assert forbidden not in serialized
    assert urlsplit(data["url"]).fragment == ""


def test_enabled_health_and_cache_redact_url(monkeypatch):
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "1")
    monkeypatch.setenv(ROUTER_URL_ENV, SECRET_URL)
    monkeypatch.setattr(
        router,
        "_probe_health",
        lambda: {"healthy": True, "error_category": None},
    )

    first = router.health_status()
    second = router.health_status()
    assert first["healthy"] is True
    assert first["enabled"] is True
    assert first["model"] == router._config_model()
    assert first["url"] == SAFE_URL
    assert second["cached"] is True
    assert second["url"] == SAFE_URL
    for item in (first, second):
        assert item["last_error_category"] is None
        assert item["probe_error_category"] is None
        assert "checked_at" in item
        assert urlsplit(item["url"]).query == ""
        assert urlsplit(item["url"]).fragment == ""


def test_health_with_empty_url_does_not_fail(monkeypatch):
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "0")
    monkeypatch.setattr(router, "_config_url", lambda: "")
    data = router.health_status()
    assert data["url"] == ""
    assert data["enabled"] is False
    assert data["healthy"] is False

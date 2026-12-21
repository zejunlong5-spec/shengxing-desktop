"""模型状态只展示配置，不因缺 Key 失败；真实调用仍必须校验凭据。"""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent import llm
from routes.llm import router as llm_router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(llm_router)
    return TestClient(app)


def test_status_succeeds_without_any_configured_key(monkeypatch):
    for cfg in llm._PROVIDERS.values():
        monkeypatch.delenv(cfg["api_key_env"], raising=False)
        fallback = cfg.get("api_key_fallback_env")
        if fallback:
            monkeypatch.delenv(fallback, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "zhipu")
    llm.set_runtime_provider(None)

    resp = _client().get("/api/llm/status")

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["current"] == "zhipu"
    assert data["model"]
    assert data["available"] == []
    assert data["current_configured"] is False
    assert {p["name"]: p["configured"] for p in data["providers"]} == {
        "zhipu": False, "deepseek": False, "qwen": False, "ollama": False,
    }


def test_status_marks_configured_provider_without_leaking_key(monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "test-only-not-a-real-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    llm.set_runtime_provider(None)

    resp = _client().get("/api/llm/status")

    assert resp.status_code == 200
    body = resp.text
    assert "test-only-not-a-real-key" not in body
    data = resp.json()["data"]
    assert data["available"] == ["zhipu"]
    assert data["current_configured"] is True
    assert next(p for p in data["providers"] if p["name"] == "zhipu")["configured"] is True


def test_real_provider_lookup_still_rejects_missing_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    try:
        llm.get_provider("deepseek")
    except RuntimeError as exc:
        assert "DEEPSEEK_API_KEY" in str(exc)
    else:
        raise AssertionError("real LLM call must still reject a missing API key")


class _Completions:
    def __init__(self, chunks, *, reject_stream_options=False):
        self.chunks = chunks
        self.reject_stream_options = reject_stream_options
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.reject_stream_options and "stream_options" in kwargs:
            error = RuntimeError("400: unknown field stream_options")
            error.status_code = 400
            raise error

        async def _stream():
            for chunk in self.chunks:
                yield chunk

        return _stream()


class _Client:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


def _content_chunk(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(
            delta=SimpleNamespace(content=text, tool_calls=None),
            finish_reason=None,
        )],
        usage=None,
    )


async def test_stream_accumulates_final_usage(monkeypatch):
    usage = SimpleNamespace(model_dump=lambda: {
        "prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15,
    })
    final_chunk = SimpleNamespace(choices=[], usage=usage)
    completions = _Completions([_content_chunk("流式"), _content_chunk("正常"), final_chunk])
    monkeypatch.setattr(llm, "get_provider", lambda provider=None: SimpleNamespace(
        name="test", model="test-model", api_key="test-key", base_url="http://test",
    ))
    monkeypatch.setattr(llm, "_get_client", lambda provider: _Client(completions))

    response = await llm.chat_stream_accumulate(
        [{"role": "user", "content": "测试"}],
    )

    assert response.content == "流式正常"
    assert response.usage["total_tokens"] == 15
    assert completions.calls[0]["stream_options"] == {"include_usage": True}


async def test_stream_retry_without_usage_option_only_before_generation(monkeypatch):
    completions = _Completions([_content_chunk("ok")], reject_stream_options=True)
    monkeypatch.setattr(llm, "get_provider", lambda provider=None: SimpleNamespace(
        name="test", model="test-model", api_key="test-key", base_url="http://test",
    ))
    monkeypatch.setattr(llm, "_get_client", lambda provider: _Client(completions))

    response = await llm.chat_stream_accumulate(
        [{"role": "user", "content": "测试"}],
    )

    assert response.content == "ok"
    assert response.usage == {}
    assert len(completions.calls) == 2
    assert "stream_options" in completions.calls[0]
    assert "stream_options" not in completions.calls[1]

"""本地路由（llama.cpp @8001）健康门禁：8001 没起时不许把 10s 超时耗在必然失败的连接上。

背景：SHENGXING_LOCAL_ROUTER_ENABLED=1 但 8001 没启动时，首轮每句话都会去连一次
本地端点。连接被拒虽快，但模型侧慢启动/端口被占时会卡到 10s 超时，用户表现为"问了半天没反应"。
"""
from __future__ import annotations

import asyncio

import pytest

from agent import local_router


def test_disabled_returns_none(monkeypatch):
    monkeypatch.delenv("SHENGXING_LOCAL_ROUTER_ENABLED", raising=False)
    assert asyncio.run(local_router.first_tool_response("打开设置")) is None


def test_unhealthy_short_circuits_before_llm_call(monkeypatch):
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "1")
    monkeypatch.setattr(local_router, "health_status", lambda: {"enabled": True, "healthy": False})

    called = {"llm": False}

    class _Boom:
        def __init__(self, *a, **k):
            called["llm"] = True
            raise AssertionError("健康不通过时不应创建 LLM 客户端")

    import openai
    monkeypatch.setattr(openai, "AsyncOpenAI", _Boom)

    assert asyncio.run(local_router.first_tool_response("明天八点叫我起床")) is None
    assert called["llm"] is False


def test_health_probe_error_does_not_block(monkeypatch):
    """健康探测自身抛异常时按"可用"继续，不能让探测故障把功能整掉。"""
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "1")

    def _boom():
        raise RuntimeError("probe exploded")

    monkeypatch.setattr(local_router, "health_status", _boom)
    # 探测崩了之后会继续往下走，这里只要求"不抛出未捕获异常"即可
    try:
        asyncio.run(local_router.first_tool_response("现在几点"))
    except AssertionError:
        raise
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"健康探测异常被泄漏到外层: {type(e).__name__}: {e}")

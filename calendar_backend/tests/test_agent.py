"""agent 层测试：纯函数 + mock LLM 后跑通 run_agent（不联网）。"""
from datetime import date, timedelta

import pytest

from agent import agent as agent_mod
from agent.llm import LLMResponse


# ── 纯函数 ──────────────────────────────────────────────────────────

def test_tool_data_parses_ok_envelope():
    assert agent_mod._tool_data('{"ok": true, "data": {"x": 1}}') == {"x": 1}
    assert agent_mod._tool_data('{"ok": true, "data": [1, 2]}') == [1, 2]


def test_tool_data_returns_none_on_bad():
    assert agent_mod._tool_data('{"ok": false, "data": 1}') is None
    assert agent_mod._tool_data("not json") is None
    assert agent_mod._tool_data('{"data": 1}') is None  # 缺 ok


def test_trim_caps_at_max_history():
    history = [{"i": i} for i in range(agent_mod._MAX_HISTORY + 5)]
    agent_mod._trim(history)
    assert len(history) == agent_mod._MAX_HISTORY


def test_day_to_date_tomorrow():
    assert agent_mod._day_to_date("明天") == (date.today() + timedelta(days=1)).isoformat()
    assert agent_mod._day_to_date("昨天") == (date.today() + timedelta(days=-1)).isoformat()
    assert agent_mod._day_to_date("不存在的词") == ""


def test_append_and_reset_history_roundtrip():
    sid = "agent_hist_sid"
    agent_mod.reset_session(sid)
    agent_mod._append_history(sid, {"role": "user", "content": "你好"})
    assert agent_mod._get_history(sid)[-1]["content"] == "你好"
    agent_mod.reset_session(sid)
    assert agent_mod._get_history(sid) == []


# ── run_agent（mock LLM，不联网）────────────────────────────────────

def _make_fake_chat(reply="测试回复", usage=None):
    async def fake_chat(history, **kw):
        return LLMResponse(content=reply, tool_calls=[], usage=usage or {})
    return fake_chat


@pytest.mark.asyncio
async def test_run_agent_returns_reply_and_persists_history(monkeypatch):
    sid = "agent_run_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(agent_mod, "chat", _make_fake_chat("你好，世界"))

    result = await agent_mod.run_agent("测试消息", sid)

    assert result["reply"] == "你好，世界"
    assert result["session_id"] == sid
    assert isinstance(result["steps"], list)
    hist = agent_mod._get_history(sid)
    assert any(m["role"] == "user" and m["content"] == "测试消息" for m in hist)
    assert hist[-1]["role"] == "assistant"
    assert hist[-1]["content"] == "你好，世界"


@pytest.mark.asyncio
async def test_run_agent_accumulates_usage(monkeypatch):
    sid = "agent_usage_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(
        agent_mod, "chat", _make_fake_chat(usage={"total_tokens": 42, "prompt_tokens": 10})
    )
    result = await agent_mod.run_agent("hi", sid)
    assert result["usage"].get("total_tokens") == 42


@pytest.mark.asyncio
async def test_run_agent_handles_location_without_crash(monkeypatch):
    sid = "agent_loc_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(agent_mod, "chat", _make_fake_chat("收到定位"))
    result = await agent_mod.run_agent(
        "附近有什么", sid, location={"lat": 30.5, "lon": 114.3}
    )
    assert result["reply"] == "收到定位"

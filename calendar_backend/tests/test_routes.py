"""routes 层测试：FastAPI TestClient 覆盖 agent 路由（mock LLM 不联网）。"""
import asyncio

import pytest

from agent import agent as agent_mod
from agent.llm import LLMResponse


def _ok(resp):
    """断言响应成功并返回 data。"""
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "success", body
    return body["data"]


# ── 纯端点（不依赖 LLM）─────────────────────────────────────────────

def test_tools_endpoint_returns_list(client):
    data = _ok(client.get("/api/agent/tools"))
    assert isinstance(data, list)
    assert len(data) > 0
    # 每个工具名都是字符串
    assert all(isinstance(name, str) for name in data)


def test_reset_endpoint(client):
    _ok(client.post("/api/agent/reset", json={"session_id": "rs1"}))


def test_session_crud_lifecycle(client):
    # 新建
    _ok(client.post("/api/agent/sessions", json={"title": "测试会话", "session_id": "sc1"}))
    # 列表包含
    data = _ok(client.get("/api/agent/sessions"))
    assert any(s["id"] == "sc1" for s in data)
    # 取消息（空）
    assert _ok(client.get("/api/agent/sessions/sc1/messages")) == []
    # 重命名
    assert _ok(client.patch("/api/agent/sessions/sc1", json={"title": "改名后"}))["title"] == "改名后"
    # 删除
    _ok(client.delete("/api/agent/sessions/sc1"))
    data = _ok(client.get("/api/agent/sessions"))
    assert all(s["id"] != "sc1" for s in data)


# ── /chat（mock LLM）────────────────────────────────────────────────

def test_chat_endpoint_with_mocked_llm(client, monkeypatch):
    async def fake_chat(history, **kw):
        return LLMResponse(content="路由回复", tool_calls=[], usage={})
    monkeypatch.setattr(agent_mod, "chat", fake_chat)

    data = _ok(client.post("/api/agent/chat", json={"message": "你好", "session_id": "rt1"}))
    assert data["reply"] == "路由回复"
    assert data["session_id"] == "rt1"


def test_chat_default_session_when_omitted(client, monkeypatch):
    async def fake_chat(history, **kw):
        return LLMResponse(content="ok", tool_calls=[], usage={})
    monkeypatch.setattr(agent_mod, "chat", fake_chat)
    data = _ok(client.post("/api/agent/chat", json={"message": "hi"}))
    assert data["session_id"] == "default"


# ── #7 回归：同会话并发必须串行 ─────────────────────────────────────

@pytest.mark.asyncio
async def test_concurrent_same_session_is_serialized(monkeypatch):
    """同 session 两个并发请求：历史 append 顺序必须 A→B，不能交错。"""
    from routes.agent import _get_session_lock

    enters = []

    async def fake_chat(history, **kw):
        enters.append(history[-1]["content"])
        await asyncio.sleep(0.05)
        return LLMResponse(content="ok", tool_calls=[], usage={})

    monkeypatch.setattr(agent_mod, "chat", fake_chat)

    async def call(msg):
        sid = "conc_sid"
        async with await _get_session_lock(sid):
            return await agent_mod.run_agent(msg, sid)

    await asyncio.gather(call("第一句"), call("第二句"))
    # 串行 → A 完整结束 B 才进入；若未加锁会出现 enter 交错
    assert enters == ["第一句", "第二句"], f"历史交错: {enters}"


@pytest.mark.asyncio
async def test_different_sessions_can_overlap(monkeypatch):
    """不同 session 不应互相阻塞（锁是 per-session 的）。"""
    from routes.agent import _get_session_lock

    order = []

    async def fake_chat(history, **kw):
        order.append(("enter", history[-1]["content"]))
        await asyncio.sleep(0.05)
        order.append(("exit", history[-1]["content"]))
        return LLMResponse(content="ok", tool_calls=[], usage={})

    monkeypatch.setattr(agent_mod, "chat", fake_chat)

    async def call(sid, msg):
        async with await _get_session_lock(sid):
            return await agent_mod.run_agent(msg, sid)

    await asyncio.gather(call("sA", "A"), call("sB", "B"))
    enters = [c for (ev, c) in order if ev == "enter"]
    # 两个不同 session：两个 enter 都应在任何 exit 之前（可并发）
    assert len(enters) == 2
    first_exit_idx = next(i for i, (ev, _) in enumerate(order) if ev == "exit")
    assert first_exit_idx >= 2, f"不同 session 被错误串行化: {order}"

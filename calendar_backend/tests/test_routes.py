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


def test_clear_task_and_delete_session_invalidate_pending(client):
    from agent import dialogue_state

    for sid in ("clear_task_route", "delete_session_route"):
        agent_mod._offline_pending[sid] = {
            "title": "会议", "date": "明天", "time": "15:00",
            "created_at": __import__("time").time(),
        }
        dialogue_state.record_results(sid, "query_events", [{"id": 9}])

    agent_mod._SESSIONS["clear_task_route"] = [
        {"role": "user", "content": "保留聊天历史"}
    ]
    _ok(client.post("/api/agent/clear-task", json={"session_id": "clear_task_route"}))
    assert "clear_task_route" not in agent_mod._offline_pending
    assert dialogue_state.get_state("clear_task_route") is None
    assert agent_mod._SESSIONS["clear_task_route"][-1]["content"] == "保留聊天历史"

    _ok(client.post("/api/agent/sessions", json={
        "title": "删除清理", "session_id": "delete_session_route",
    }))
    _ok(client.delete("/api/agent/sessions/delete_session_route"))
    assert "delete_session_route" not in agent_mod._offline_pending
    assert dialogue_state.get_state("delete_session_route") is None


def test_session_list_and_messages_storage_errors_are_not_empty_success(client, monkeypatch):
    from agent import chat_store

    def broken_list():
        raise RuntimeError("database is locked")

    def broken_messages(session_id):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(chat_store, "list_sessions", broken_list)
    resp = client.get("/api/agent/sessions")
    assert resp.status_code == 503

    monkeypatch.setattr(chat_store, "get_messages", broken_messages)
    resp = client.get("/api/agent/sessions/sc1/messages")
    assert resp.status_code == 503


def test_create_session_storage_error_is_not_success(client, monkeypatch):
    from agent import chat_store

    def broken_create(session_id=None, title=None):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(chat_store, "create_session", broken_create)
    resp = client.post("/api/agent/sessions", json={"title": "失败测试"})
    assert resp.status_code == 503


def test_delete_session_storage_error_is_not_success_and_missing_is_idempotent(client, monkeypatch):
    from agent import chat_store

    def broken_delete(session_id):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(chat_store, "delete_session", broken_delete)
    resp = client.delete("/api/agent/sessions/sc1")
    assert resp.status_code == 503

    monkeypatch.setattr(chat_store, "delete_session", lambda session_id: False)
    resp = client.delete("/api/agent/sessions/sc1")
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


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
    # CI 无本地 .env：_cloud_configured 需要有 Key 才走云端(mock)路径而非离线路径
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")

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
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env，需显式配置

    async def call(msg):
        sid = "conc_sid"
        async with await _get_session_lock(sid):
            return await agent_mod.run_agent(msg, sid)

    await asyncio.gather(call("第一句"), call("第二句"))
    # 串行 → A 完整结束 B 才进入；若未加锁会出现 enter 交错
    assert enters == ["第一句", "第二句"], f"历史交错: {enters}"


@pytest.mark.asyncio
async def test_sse_disconnect_cancels_agent_and_releases_session_lock(monkeypatch):
    """真实 ASGI 断连必须取消后台 agent，并在响应结束时释放同会话锁。"""
    from routes import agent as agent_routes

    sid = "sse_disconnect_lock"
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_run_agent(message, session_id, **kwargs):
        if message == "下一条":
            return {"reply": "下一条完成", "steps": []}
        started.set()
        kwargs["on_delta"]("部分回复")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(agent_routes, "run_agent", fake_run_agent)
    response = await agent_routes.agent_chat_stream(
        agent_routes.ChatReq(message="写长文", session_id=sid)
    )

    async def receive():
        await asyncio.wait_for(started.wait(), timeout=2)
        return {"type": "http.disconnect"}

    sent = []

    async def send(message):
        sent.append(message)

    # uvicorn 当前使用 ASGI spec 2.3：Starlette 会并发监听 http.disconnect，
    # 并取消 StreamingResponse；这与浏览器 abort 后断开 TCP 的路径一致。
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/agent/chat/stream",
        "raw_path": b"/api/agent/chat/stream",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }
    await asyncio.wait_for(response(scope, receive, send), timeout=3)

    assert cancelled.is_set(), "客户端断开后 run_agent 未收到 CancelledError"
    lock = await agent_routes._get_session_lock(sid)
    assert not lock.locked(), "SSE 响应结束后会话锁仍被占用"

    # 不停留在“锁最终会释放”的推测：下一条同会话消息必须实际完成。
    result = await asyncio.wait_for(
        agent_routes.agent_chat(agent_routes.ChatReq(message="下一条", session_id=sid)),
        timeout=2,
    )
    assert result["data"]["reply"] == "下一条完成"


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
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env，需显式配置

    async def call(sid, msg):
        async with await _get_session_lock(sid):
            return await agent_mod.run_agent(msg, sid)

    await asyncio.gather(call("sA", "A"), call("sB", "B"))
    enters = [c for (ev, c) in order if ev == "enter"]
    # 两个不同 session：两个 enter 都应在任何 exit 之前（可并发）
    assert len(enters) == 2
    first_exit_idx = next(i for i, (ev, _) in enumerate(order) if ev == "exit")
    assert first_exit_idx >= 2, f"不同 session 被错误串行化: {order}"

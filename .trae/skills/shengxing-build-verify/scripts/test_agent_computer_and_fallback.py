"""Agent 级电脑控制协议与离线回退测试；不访问真实数据库/云端/桌面。"""
import asyncio

import agent.agent as agent
from agent import computer_control


def test_run_agent_returns_structured_action_without_llm(monkeypatch):
    sid = "computer_agent_safe"
    agent.reset_session(sid)

    async def boom_chat(*a, **k):
        raise AssertionError("computer control must not call cloud")

    monkeypatch.setattr(agent, "chat", boom_chat)
    result = asyncio.run(agent.run_agent("打开计算器", sid))
    assert result["computer_action"] == {"action": "open_app", "appId": "calculator"}
    assert result["reply"]
    agent.reset_session(sid)


def test_run_agent_refuses_dangerous_before_llm(monkeypatch):
    sid = "computer_agent_danger"
    agent.reset_session(sid)

    async def boom_chat(*a, **k):
        raise AssertionError("dangerous command must not call cloud")

    monkeypatch.setattr(agent, "chat", boom_chat)
    result = asyncio.run(agent.run_agent("帮我关机", sid))
    assert result["computer_action"] is None
    assert "不能执行" in result["reply"]
    agent.reset_session(sid)


def test_cloud_exception_falls_back_to_offline(monkeypatch):
    sid = "offline_cloud_error"
    agent.reset_session(sid)
    calls = {"chat": 0, "created": 0}

    async def fail_chat(*a, **k):
        calls["chat"] += 1
        raise RuntimeError("simulated cloud timeout")

    def fake_execute(name, args, session_id=""):
        if name == "create_event":
            calls["created"] += 1
            assert args["event_date"] == "2026-12-11"
            assert args["event_time"] == "15:00"
            return '{"ok":true,"data":{"id":1,"title":"会议"}}'
        raise AssertionError(name)

    monkeypatch.setattr(agent, "chat", fail_chat)
    monkeypatch.setattr(agent, "_cloud_configured", lambda provider=None: True)

    async def no_local(*a, **k):
        return None

    monkeypatch.setattr(agent.local_router, "first_tool_response", no_local)
    monkeypatch.setattr(agent, "execute_tool", fake_execute)
    monkeypatch.setattr(agent, "_day_to_date", lambda w: "2026-12-11" if w == "明天" else "")
    # 避免写真实聊天数据库，但保留本轮内存历史，供固定确认问句校验读取。
    history = []

    def append_history(_sid, message):
        history.append(message)

    monkeypatch.setattr(agent, "_append_history", append_history)
    monkeypatch.setattr(agent, "_get_history", lambda _sid: history)

    result = asyncio.run(agent.run_agent("明天下午三点加个会议", sid))
    assert result.get("cloud_fallback") is True
    assert "请确认" in result["reply"]
    assert calls["created"] == 0  # 先确认，不直接写

    pending = agent._offline_pending[sid]
    assert pending["title"] == "会议"
    assert pending["time"] == "下午三点"

    confirm = asyncio.run(agent.run_agent("确认", sid))
    assert calls["created"] == 1
    assert "已创建" in confirm["reply"]
    agent._offline_pending.pop(sid, None)


def test_trip_query_is_not_hijacked_by_schedule_fast_path(monkeypatch):
    sid = "trip_not_schedule"
    agent.reset_session(sid)

    def forbidden_tool(*a, **k):
        raise AssertionError("trip sentence must not execute query_events")

    monkeypatch.setattr(agent, "execute_tool", forbidden_tool)
    result = agent._try_fast_path("查明天去北京的火车", sid)
    assert result is None
    # 上下文入口必须把它识别为 trip，而不是 schedule query。
    from agent import dialogue_state
    ctx = dialogue_state.apply_context("查明天去北京的火车", sid)
    assert ctx.text == "查明天去北京的火车"
    snapshot = dialogue_state.get_state(sid)
    assert snapshot["task"] == dialogue_state.TASK_TRIP_QUERY
    assert snapshot["slots"].get("to_city") == "北京"
    assert snapshot["slots"].get("date") == "明天"
    dialogue_state.clear(sid)


def test_every_parsed_action_matches_frontend_vocabulary():
    # 与 computerAction.js 的集合保持一致，防止前后端枚举漂移。
    expected = {
        "volume_up", "volume_down", "volume_mute", "media_play_pause",
        "media_next", "media_previous", "screenshot", "open_app",
    }
    samples = ["音量大一点", "音量小一点", "静音", "播放", "下一首", "上一首", "截屏", "打开微信"]
    seen = set()
    for text in samples:
        result = computer_control.parse_command(text)
        seen.add(result["action"]["action"])
    assert seen == expected

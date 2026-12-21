"""Review R1 / I1-I4 的真实反例回归。"""
import asyncio

import agent.agent as agent
from agent import dialogue_state
from agent.llm import LLMResponse


def _no_history(monkeypatch):
    # 只屏蔽 DB 写穿；必须保留内存历史，否则“本轮用户确认”不在 history 中。
    from agent import chat_store
    monkeypatch.setattr(chat_store, "append_message", lambda *a, **k: None)


def test_update_directive_is_not_confirmation(monkeypatch):
    sid = "review_update_confirm"
    agent.reset_session(sid)
    _no_history(monkeypatch)
    calls = []
    chat_calls = []

    async def fake_chat(*a, **k):
        # 同一轮出现 tool 结果后，让模型给出最终中文回复。
        chat_calls.append(1)
        if any(m.get("role") == "tool" for m in a[0]):
            return LLMResponse(content="请确认是否修改这条日程。", usage={})
        # agent.chat 的统一返回值是 LLMResponse，工具调用已是普通 dict。
        return LLMResponse(
            content="",
            tool_calls=[{
                "id": "tc1",
                "name": "update_event",
                "arguments": '{"event_id": 2, "event_date": "2026-12-13"}',
            }],
            usage={},
        )

    monkeypatch.setattr(agent, "chat", fake_chat)
    monkeypatch.setattr(agent, "_cloud_configured", lambda provider=None: True)

    async def no_local(*a, **k):
        return None

    monkeypatch.setattr(agent.local_router, "first_tool_response", no_local)
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: calls.append(a) or '{"ok":true}')

    # 历史里没有“助手请求确认”，即使文本含“改到”也不得执行。
    result = asyncio.run(agent.run_agent("把第二个改到后天", sid))
    assert calls == [], calls
    assert "确认" in result["reply"]

    # 模拟上一轮助手已明确询问；本轮“对”才允许 update。
    agent._SESSIONS[sid] = [
        {"role": "user", "content": "把第二个改到后天"},
        {"role": "assistant", "content": "确认要修改明天14:00的例会吗？"},
    ]
    result = asyncio.run(agent.run_agent("对", sid))
    assert len(calls) == 1 and calls[0][0] == "update_event", calls
    agent.reset_session(sid)


def test_confirmation_gate_rejects_new_instruction_and_cancel_notice():
    history = [
        {"role": "user", "content": "把第二个改到后天"},
        {"role": "assistant", "content": "确认要修改明天14:00的例会吗？"},
        {"role": "user", "content": "对"},
    ]
    assert agent._confirmation_requested(history[-2]["content"]) is True
    assert agent._affirmative_only(history[-1]["content"]) is True
    for phrase in ["确认。", "对的", "可以的", "行吧"]:
        assert agent._affirmative_only(phrase) is True, phrase
    for phrase in ["对，改到后天", "确认，顺便把标题改成周报", "不确定"]:
        assert agent._affirmative_only(phrase) is False, phrase
    assert agent._confirmation_requested("已取消修改，还有其他需要吗？") is False
    assert agent._confirmation_requested("你想把它改到哪天？") is False
    # 完整授权（目标绑定、一次性消费、TTL）由仓库内
    # tests/test_review_dialogue_regressions.py 的 Agent 级探针覆盖。


def test_fast_query_records_real_event_ids(monkeypatch):
    sid = "review_index_results"
    agent.reset_session(sid)
    monkeypatch.setattr(agent, "_day_to_date", lambda w: "2026-12-11")
    rows = [
        {"id": 41, "title": "答辩", "event_time": "09:00"},
        {"id": 42, "title": "例会", "event_time": "14:00"},
    ]
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: __import__("json").dumps({
        "ok": True, "data": rows,
    }, ensure_ascii=False))
    result = agent._try_fast_path("我明天有什么安排", sid)
    assert result is not None
    state = dialogue_state.get_state(sid)
    assert [x["id"] for x in state["last_results"]] == [41, 42]

    ctx = dialogue_state.apply_context("把第二个改到后天", sid)
    assert "42" in ctx.text and "event_id=42" in ctx.text, ctx.text
    agent.reset_session(sid)


def test_full_query_dict_list_records_ids():
    sid = "review_dict_events"
    agent.reset_session(sid)
    dialogue_state.record_results(sid, "query_events", {
        "events": [{"event_id": 7, "title": "A"}, {"event_id": 8, "title": "B"}]
    })
    state = dialogue_state.get_state(sid)
    assert len(state["last_results"]) == 2
    ctx = dialogue_state.apply_context("删除第一个", sid)
    assert "event_id=7" in ctx.text
    agent.reset_session(sid)


def test_train_days_results_support_index_reference():
    sid = "review_train_days"
    agent.reset_session(sid)
    dialogue_state.record_results(sid, "query_trains", {
        "days": [{"date": "2026-12-12", "trains": [
            {"train_no": "G30", "depart_time": "18:52"},
            {"train_no": "G32", "depart_time": "19:25"},
        ]}]
    })
    state = dialogue_state.get_state(sid)
    assert [x["train_no"] for x in state["last_results"]] == ["G30", "G32"]
    ctx = dialogue_state.apply_context("选第二个", sid)
    assert ctx.rewritten and "G32" in ctx.text, ctx.text
    agent.reset_session(sid)


def test_period_then_clock_completes_time():
    sid = "review_period_clock"
    agent.reset_session(sid)
    first = dialogue_state.apply_context("帮我加个会", sid)
    assert first.reply and "日期" in first.reply and "时间" in first.reply
    second = dialogue_state.apply_context("明天下午", sid)
    assert second.reply and "时间" in second.reply, second
    assert dialogue_state.get_state(sid)["pending_missing"] == ["time"]
    third = dialogue_state.apply_context("三点", sid)
    assert third.rewritten, third
    assert "15:00" in third.text, third.text
    state = dialogue_state.get_state(sid)
    assert state["slots"]["date"] == "明天"
    dialogue_state.clear(sid)


def test_topic_switch_and_exit_clear_trip():
    for phrase in ["北京天气怎么样", "结束导航", "不听了"]:
        sid = "review_clear_" + str(abs(hash(phrase)))
        agent.reset_session(sid)
        dialogue_state.apply_context("查明天去北京的火车", sid)
        assert dialogue_state.get_state(sid) is not None
        dialogue_state.apply_context(phrase, sid)
        assert dialogue_state.get_state(sid) is None, phrase
        dialogue_state.clear(sid)


def test_reset_invalidates_offline_pending(monkeypatch):
    sid = "review_pending_reset"
    agent.reset_session(sid)
    agent._offline_pending[sid] = {
        "title": "会议", "date": "2026-12-11", "time": "15:00",
        "created_at": __import__("time").time(),
    }
    calls = []
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: calls.append(a))
    agent.reset_session(sid)
    assert sid not in agent._offline_pending
    result = agent._try_offline_path("确认", sid)
    # 没有 pending 时不应走“确认并创建”；返回 None 或非创建回复均可。
    assert calls == []
    assert result is None or "已创建" not in result.get("reply", "")


def test_topic_switch_invalidates_offline_pending(monkeypatch):
    sid = "review_pending_topic"
    agent.reset_session(sid)
    _no_history(monkeypatch)
    monkeypatch.setattr(agent, "_cloud_configured", lambda provider=None: False)
    calls = []
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: calls.append(a) or '{"ok":true}')

    async def no_cloud(*a, **k):
        raise AssertionError("offline fallback must not call cloud chat")

    monkeypatch.setattr(agent, "chat", no_cloud)
    agent._offline_pending[sid] = {
        "title": "会议", "date": "2026-12-11", "time": "15:00",
        "created_at": __import__("time").time(),
    }
    asyncio.run(agent.run_agent("北京天气怎么样", sid))
    assert sid not in agent._offline_pending
    calls_after_topic = list(calls)
    result = asyncio.run(agent.run_agent("确认", sid))
    assert calls == calls_after_topic, calls
    assert "已创建" not in result["reply"]
    agent.reset_session(sid)


def test_pending_confirmation_is_session_scoped(monkeypatch):
    owner = "review_pending_owner"
    other = "review_pending_other"
    agent.reset_session(owner)
    agent.reset_session(other)
    agent._offline_pending[owner] = {
        "title": "所有者的会议", "date": "2026-12-11", "time": "15:00",
        "created_at": __import__("time").time(),
    }
    calls = []
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: calls.append(a))
    result = agent._try_offline_path("确认", other)
    assert calls == []
    assert "已创建" not in (result or {}).get("reply", "")
    assert owner in agent._offline_pending
    agent.reset_session(owner)
    agent.reset_session(other)


def test_expired_pending_does_not_create(monkeypatch):
    sid = "review_pending_ttl"
    agent.reset_session(sid)
    agent._offline_pending[sid] = {
        "title": "会议", "date": "2026-12-11", "time": "15:00",
        "created_at": __import__("time").time() - 301,
    }
    calls = []
    monkeypatch.setattr(agent, "execute_tool", lambda *a, **k: calls.append(a))
    agent._try_offline_path("确认", sid)
    assert calls == []
    agent.reset_session(sid)

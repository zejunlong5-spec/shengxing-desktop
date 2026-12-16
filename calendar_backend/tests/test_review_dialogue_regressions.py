"""R2 确认闸门回归：令牌绑定、单次消费、清理/TTL/跨会话失效，以及 HTTP 不可关闭。

驱动真实 run_agent 工具循环（monkeypatch chat + execute_tool），不联网、不碰
生产 DB，也不依赖本地学生 8001。
"""
import asyncio
import json
import time
from datetime import date, timedelta

import pytest

from agent import agent as agent_mod
from agent import dialogue_state as ds_mod
from agent.llm import LLMResponse


UPDATE_42 = {"event_id": "42", "title": "复诊", "date": "2026-12-13", "time": "09:00"}
UPDATE_99 = {"event_id": "99", "title": "复诊", "date": "2026-12-13", "time": "09:00"}


def _tc(name, args, cid="c1"):
    return {"id": cid, "name": name, "arguments": json.dumps(args, ensure_ascii=False)}


def _resp(content="", calls=None):
    return LLMResponse(content=content, tool_calls=calls or [], usage={})


@pytest.fixture(autouse=True)
def _no_cloud_or_local(monkeypatch):
    """强制走真实 LLM 工具循环，不触发离线路径/本地学生。"""
    monkeypatch.setattr(agent_mod, "_cloud_configured", lambda *a, **k: True)

    async def _no_local(*a, **k):
        return None
    monkeypatch.setattr(agent_mod.local_router, "first_tool_response", _no_local)
    calls = []

    def fake_exec(name, args, sid):
        calls.append((name, dict(args or {}), sid))
        return json.dumps({"ok": True, "msg": "done", "event_id": args.get("event_id")})
    monkeypatch.setattr(agent_mod, "execute_tool", fake_exec)
    return calls


def _run(msg, sid):
    return asyncio.run(agent_mod.run_agent(msg, sid))


def _install_chat(monkeypatch, script):
    q = list(script)

    async def fake(history, **kw):
        return q.pop(0)
    monkeypatch.setattr(agent_mod, "chat", fake)
    return q


def test_update_requires_confirmation_then_executes_once(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_once"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="好的，请确认是否要修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="已修改。"),
        _resp(content="当前没有待确认的操作。"),
    ])

    blocked = _run("把第二条改到明天上午九点", sid)
    assert calls == [], f"未确认不应执行，实际 {calls}"
    assert sid in agent_mod._event_confirm_pending

    confirmed = _run("确认", sid)
    assert len(calls) == 1, f"确认后应只执行一次，实际 {calls}"
    assert calls[0][1]["event_id"] == "42"
    assert sid not in agent_mod._event_confirm_pending

    _run("确认", sid)
    assert len(calls) == 1, "令牌已消费，再次确认不应重复执行"


def test_same_turn_duplicate_update_consumed_once(monkeypatch, _no_cloud_or_local):
    """同轮并发两个相同 update：锁保证令牌只消费一次。"""
    calls = _no_cloud_or_local
    sid = "gate_dup"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_42, "a"), _tc("update_event", UPDATE_42, "b")]),
        _resp(content="已修改。"),
    ])
    _run("修改第二条日程", sid)
    _run("确认", sid)
    executed = [c for c in calls if c[0] == "update_event"]
    assert len(executed) == 1, f"同轮重复调用应只执行一次，实际 {executed}"


def test_different_event_id_not_authorized_by_old_token(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_mismatch"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_99)]),
        _resp(content="目标变了，请重新确认。"),
    ])
    _run("修改第二条日程", sid)
    _run("确认", sid)
    assert calls == [], "换了 event_id 不应复用旧确认令牌"


def test_backend_replaces_freeform_question_with_single_safe_prompt(
    monkeypatch, _no_cloud_or_local
):
    """模型即使生成选择问句，用户实际收到和下一轮历史也必须是固定单一问句。"""
    calls = _no_cloud_or_local
    sid = "gate_normalized_prompt"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认修改第二条，或者第三条？"),
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="已修改。"),
    ])
    first = _run("修改第二条日程", sid)
    assert first["reply"] == "请确认是否修改这条日程？"
    second = _run("确认", sid)
    assert len([c for c in calls if c[0] == "update_event"]) == 1
    assert second["reply"] == "已修改。"


def test_explicit_new_target_gets_its_own_confirmation(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_new_target_r4"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42, "a")]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_99, "b")]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_99, "c")]),
        _resp(content="已修改。"),
    ])
    _run("修改第二条日程", sid)
    _run("把 event_id=99 的日程改到后天", sid)
    assert [c for c in calls if c[0] == "update_event"] == []
    assert sid in agent_mod._event_confirm_pending
    _run("确认", sid)
    updates = [c for c in calls if c[0] == "update_event"]
    assert len(updates) == 1
    assert updates[0][1]["event_id"] == "99"


def test_token_invalidated_after_clear_task(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_clear"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(content="当前没有待确认的操作。"),
    ])
    _run("修改第二条日程", sid)
    assert sid in agent_mod._event_confirm_pending
    agent_mod.clear_task_context(sid)
    _run("确认", sid)
    assert calls == []
    assert sid not in agent_mod._event_confirm_pending


def test_token_invalidated_after_reset(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_reset"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(content="当前没有待确认的操作。"),
    ])
    _run("修改第二条日程", sid)
    agent_mod.reset_session(sid)
    _run("确认", sid)
    assert calls == []


def test_token_not_shared_across_sessions(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(content="当前没有待确认的操作。"),
    ])
    _run("修改第二条日程", "sess_a")
    _run("确认", "sess_b")
    assert calls == [], "会话 A 的确认令牌不能被会话 B 使用"


def test_token_expired_after_ttl(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "gate_ttl"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(content="当前没有待确认的操作。"),
    ])
    _run("修改第二条日程", sid)
    agent_mod._event_confirm_pending[sid]["created_at"] = time.time() - 400
    _run("确认", sid)
    assert calls == [], "超过 TTL 的确认令牌应失效"


def test_confirmation_requested_rejects_choice_questions():
    assert agent_mod._confirmation_requested("请确认是否删除这条日程？")
    assert agent_mod._confirmation_requested("是否确定要修改这条日程？")
    # 选择目标的问句不是对具体操作的是非确认
    assert not agent_mod._confirmation_requested("请确认要修改哪一条？")
    assert not agent_mod._confirmation_requested("要修改哪一天的日程？")
    assert not agent_mod._confirmation_requested("请确认是修改第二条还是第三条日程？")


def test_choice_question_then_confirm_cannot_execute(monkeypatch, _no_cloud_or_local):
    """R3 F1：即使持久化历史是选择问句，下一轮“确认”也必须零写入。"""
    calls = _no_cloud_or_local
    sid = "gate_choice_question"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="还没有确定要修改哪一条，请先选择目标。"),
    ])
    agent_mod._remember_event_confirmation(sid, "update_event", UPDATE_42, "old-turn")
    agent_mod._append_history(sid, {"role": "user", "content": "修改日程"})
    agent_mod._append_history(sid, {
        "role": "assistant", "content": "请确认是修改第二条还是第三条日程？",
    })

    _run("确认", sid)
    assert calls == [], "目标选择问句后的泛化确认不得执行更新"
    assert sid not in agent_mod._event_confirm_pending, \
        "无效确认不得被外层重新登记为新令牌"


@pytest.mark.parametrize("label,tool,question,reply", [
    ("comma_or", "update_event", "请确认修改第二条，或者第三条？", "确认"),
    ("slash_choice", "update_event", "请确认修改第二条/第三条？", "确认"),
    ("negative_delete", "delete_event", "你确定不删除这条日程吗？", "确认"),
    ("negative_update", "update_event", "请确认不要修改这条日程，好吗？", "确认"),
    ("mixed_scope", "update_event", "请确认是否只修改第二条，不删除第三条？", "确认"),
    ("verb_mismatch", "update_event", "请确认是否修改这条日程？", "确认删除"),
])
def test_r4_ambiguous_or_wrong_action_confirmation_zero_write(
    monkeypatch, _no_cloud_or_local, label, tool, question, reply
):
    calls = _no_cloud_or_local
    sid = "r4_attack_" + label
    args = UPDATE_42 if tool == "update_event" else {
        "event_id": "42", "title": "复诊", "date": "2026-12-13",
    }
    agent_mod._remember_event_confirmation(sid, tool, args, "old-turn")
    agent_mod._append_history(sid, {"role": "user", "content": "处理第二条日程"})
    agent_mod._append_history(sid, {"role": "assistant", "content": question})
    _install_chat(monkeypatch, [
        _resp(calls=[_tc(tool, args, "retry")]),
        _resp(content="操作未获明确授权，未执行。"),
    ])
    _run(reply, sid)
    assert calls == [], f"{label} 不应执行写操作，实际 {calls}"
    assert sid not in agent_mod._event_confirm_pending


def test_duplicate_after_one_confirmation_does_not_rearm(monkeypatch, _no_cloud_or_local):
    """R3 advisory：确认轮同批第二个写调用被拒后不得生成下一次可确认令牌。"""
    calls = _no_cloud_or_local
    sid = "gate_no_rearm_after_consume"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42)]),
        _resp(content="请确认是否修改这条日程？"),
        _resp(calls=[_tc("update_event", UPDATE_42, "a"),
                     _tc("update_event", UPDATE_42, "b")]),
        _resp(content="已处理。"),
        _resp(content="请确认是否修改这条日程？"),
    ])
    _run("修改第二条日程", sid)
    _run("确认", sid)
    assert len(calls) == 1
    assert sid not in agent_mod._event_confirm_pending


def test_http_confirm_gate_false_is_ignored(monkeypatch, app):
    """I-10：路由层收到 confirm_gate:false 也必须强制启用硬闸门。"""
    captured = {}

    async def fake_run(msg, sid, **kw):
        captured["confirm_gate"] = kw.get("confirm_gate")
        captured["msg"] = msg
        return {"reply": "ok", "session_id": sid}
    monkeypatch.setattr("routes.agent.run_agent", fake_run)

    from fastapi.testclient import TestClient
    client = TestClient(app)
    resp = client.post("/api/agent/chat", json={
        "message": "删第二条", "session_id": "http_gate", "confirm_gate": False,
    })
    assert resp.status_code == 200
    assert captured["confirm_gate"] is True, "HTTP 调用方不得关闭确认闸门"


# ── I-11：序号指代先于新任务分类 ──────────────────────────────────

def _seed_events(sid):
    ds_mod.clear(sid)
    ds_mod.record_results(sid, "query_events", [
        {"event_id": "e1", "title": "晨会", "event_time": "09:00"},
        {"event_id": "e2", "title": "复诊", "event_time": "14:00"},
    ])


def test_delete_second_injects_event_id_before_new_task():
    sid = "i11_delete_second"
    _seed_events(sid)
    action = ds_mod.apply_context("删除第二个日程", sid)
    assert action.rewritten is True
    assert "e2" in action.text
    assert "删除" in action.text
    snap = ds_mod.get_state(sid)
    assert len(snap["last_results"]) == 2, "序号指代不应清空最近结果"


def test_cancel_first_injects_event_id():
    sid = "i11_cancel_first"
    _seed_events(sid)
    action = ds_mod.apply_context("取消第一个会议", sid)
    assert action.rewritten is True
    assert "e1" in action.text


def test_index_out_of_range_does_not_pick_any():
    sid = "i11_oob"
    _seed_events(sid)
    action = ds_mod.apply_context("删除第三个日程", sid)
    assert action.rewritten is False
    assert action.reset_pending is True, "越界序号不任意选择，交由 LLM 提示"
    assert len(ds_mod.get_state(sid)["last_results"]) == 2


def test_new_task_without_index_still_clears_results():
    """真正的新任务（无序号）仍必须清空旧查询结果，避免串台。"""
    sid = "i11_new_task_clear"
    _seed_events(sid)
    action = ds_mod.apply_context("提醒我明天开周会", sid)
    assert action.rewritten is False
    snap = ds_mod.get_state(sid)
    assert not snap or not snap["last_results"]


@pytest.mark.parametrize("command", [
    "声音大一点",
    "大声一点",
    "关闭当前网页",
    "关掉这个页面",
    "把网页关掉",
    "把这个页面关了",
    "将浏览器关闭",
    "网页关掉",
    "关闭标签页",
])
def test_computer_and_page_commands_clear_trip_context(command):
    """R3 F2：固定电脑/页面命令后，省略条件的追问不得复用旧行程。"""
    sid = "r3_boundary_" + str(abs(hash(command)))
    ds_mod.clear(sid)
    ds_mod.apply_context("查明天去北京的火车", sid)
    assert ds_mod.get_state(sid), "前置条件应建立行程上下文"

    boundary = ds_mod.apply_context(command, sid)
    assert boundary.reset_pending is True
    assert not ds_mod.get_state(sid), f"{command} 后旧任务必须清空"

    follow = ds_mod.apply_context("改成高铁", sid)
    assert follow.rewritten is False
    assert "北京" not in follow.text and "明天" not in follow.text


# ── R5 F1/F3：多目标整批失败关闭、序号动作不可被模型换工具 ──────────

@pytest.mark.parametrize("iteration", range(6))
def test_r5_multiple_update_targets_fail_closed_every_time(
    monkeypatch, _no_cloud_or_local, iteration
):
    calls = _no_cloud_or_local
    sid = f"r5_multi_update_{iteration}"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42, "a"),
                     _tc("update_event", UPDATE_99, "b")]),
        _resp(content="请选择目标"),
        _resp(calls=[_tc("update_event", UPDATE_42, "c"),
                     _tc("update_event", UPDATE_99, "d")]),
        _resp(content="已处理"),
    ])
    first = _run("把第二条和第三条都改到后天", sid)
    assert "一次只能确认一项" in first["reply"]
    assert sid not in agent_mod._event_confirm_pending
    _run("确认", sid)
    assert calls == [], "多目标批次及其后的泛化确认均不得执行或重新登记令牌"
    assert sid not in agent_mod._event_confirm_pending


def test_r5_update_and_delete_same_batch_zero_execution(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "r5_mixed_write_batch"
    delete_args = {"event_id": "42"}
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42, "a"),
                     _tc("delete_event", delete_args, "b")]),
        _resp(content="请确认"),
        _resp(calls=[_tc("update_event", UPDATE_42, "c"),
                     _tc("delete_event", delete_args, "d")]),
        _resp(content="已处理"),
    ])
    _run("修改并删除第二条", sid)
    assert sid not in agent_mod._event_confirm_pending
    _run("确认", sid)
    assert calls == []


def test_r5_negative_delete_cannot_turn_modification_into_delete(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "r5_negative_delete_chain"
    _seed_events(sid)
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "wrong")]),
        _resp(content="请确认是否删除这条日程？"),
        _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "retry")]),
        _resp(content="已删除"),
    ])
    first = _run("把第二个改到后天，不要删除", sid)
    assert "未获明确授权" in first["reply"]
    assert sid not in agent_mod._event_confirm_pending
    _run("确认", sid)
    assert [c for c in calls if c[0] in ("update_event", "delete_event")] == []
    assert sid not in agent_mod._event_confirm_pending


def test_r5_non_calendar_objects_are_not_index_rewritten():
    for text in ("删除第二个文件", "删除第二个文件夹",
                 "结束第二个进程", "把第二个进程关掉"):
        sid = "r5_non_calendar_" + str(abs(hash(text)))
        _seed_events(sid)
        action = ds_mod.apply_context(text, sid)
        assert action.rewritten is False, text
        assert "event_id" not in action.text, text


def test_r5_explicit_modify_with_yao_is_not_booking():
    sid = "r5_modify_with_yao"
    _seed_events(sid)
    action = ds_mod.apply_context("我要修改第二个日程", sid)
    assert action.allowed_write_tools == frozenset({"update_event"})
    assert "预订" not in action.text and "修改日程" in action.text


# ── R6：同轮重新武装、跨 provider、否定语序与非日程写权限 ──────────

@pytest.mark.parametrize("second_call", ["update", "delete"])
def test_r6_mixed_batch_cannot_rearm_with_same_turn_single_write(
    monkeypatch, _no_cloud_or_local, second_call
):
    calls = _no_cloud_or_local
    sid = f"r6_same_turn_lock_{second_call}"
    retry = (_tc("update_event", UPDATE_42, "single") if second_call == "update"
             else _tc("delete_event", {"event_id": "42"}, "single"))
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("update_event", UPDATE_42, "a"),
                     _tc("update_event", UPDATE_99, "b")]),
        _resp(calls=[retry]),
        _resp(content="已处理"),
        _resp(calls=[_tc("update_event", UPDATE_42, "confirm")]),
        _resp(content="已处理"),
    ])
    _run("把第二条和第三条都处理一下", sid)
    assert sid not in agent_mod._event_confirm_pending
    _run("确认", sid)
    assert calls == [], "多目标被拒后，同轮单发及下一轮确认都不得执行"
    assert sid not in agent_mod._event_confirm_pending


def test_r6_offline_pending_cannot_activate_cloud_create_after_forged_history(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "r6_cross_provider_create"
    agent_mod._cloud_configured = lambda *a, **k: False
    first = _run("明天下午三点加个会议", sid)
    assert "请确认" in first["reply"] and sid in agent_mod._offline_pending
    agent_mod._append_history(sid, {
        "role": "assistant", "content": "你要创建会议还是取消？请选择。",
    })
    agent_mod._cloud_configured = lambda *a, **k: True
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", {
            "title": "会议", "start": "2026-12-12 15:00",
        })]),
        _resp(content="已创建"),
    ])
    result = _run("确认", sid)
    assert "没有找到明确的新增确认请求" in result["reply"]
    assert [c for c in calls if c[0] == "create_event"] == []
    assert sid not in agent_mod._offline_pending
    assert sid not in agent_mod._event_confirm_pending


def test_r6_negative_after_index_keeps_update_only(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "r6_negative_after_index"
    _seed_events(sid)
    action = ds_mod.apply_context("第二个不删除，改到后天", sid)
    assert action.allowed_write_tools == frozenset({"update_event"})
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "wrong")]),
        _resp(content="请确认是否删除这条日程？"),
        _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "retry")]),
        _resp(content="已删除"),
    ])
    _run("第二个不删除，改到后天", sid)
    assert sid not in agent_mod._event_confirm_pending
    _run("确认", sid)
    assert [c for c in calls if c[0] in ("update_event", "delete_event")] == []


def test_r6_non_calendar_object_blocks_all_calendar_writes(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "r6_view_document_model_delete"
    _seed_events(sid)
    action = ds_mod.apply_context("查看第二个文档", sid)
    assert action.allowed_write_tools == frozenset()
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "wrong")]),
        _resp(content="请确认是否删除这条日程？"),
    ])
    _run("查看第二个文档", sid)
    assert calls == []
    assert sid not in agent_mod._event_confirm_pending


@pytest.mark.parametrize("text", [
    "删除第二个文档", "删除第二个照片", "删除第二个图片",
    "删除第二个视频", "删除第二个音乐",
])
def test_r6_more_non_calendar_objects_not_rewritten(text):
    sid = "r6_more_objects_" + str(abs(hash(text)))
    _seed_events(sid)
    action = ds_mod.apply_context(text, sid)
    assert action.rewritten is False
    assert action.allowed_write_tools == frozenset()


# ── R7：确认动作不匹配、复杂否定、多目标与更多对象 ────────────────

@pytest.mark.parametrize("confirm_text", ["确认", "确认删除", "确认修改", "确定", "好的"])
def test_r7_offline_pending_any_mismatched_confirmation_stops_before_cloud(
    monkeypatch, _no_cloud_or_local, confirm_text
):
    calls = _no_cloud_or_local
    sid = "r7_offline_mismatch_" + str(abs(hash(confirm_text)))
    agent_mod._cloud_configured = lambda *a, **k: False
    _run("明天下午三点加个会议", sid)
    agent_mod._append_history(sid, {
        "role": "assistant", "content": "请选择创建、修改或取消。",
    })
    agent_mod._cloud_configured = lambda *a, **k: True

    async def forbidden_chat(*a, **k):
        raise AssertionError("mismatched offline confirmation must not reach cloud")

    monkeypatch.setattr(agent_mod, "chat", forbidden_chat)
    result = _run(confirm_text, sid)
    assert "取消" in result["reply"]
    assert [c for c in calls if c[0] == "create_event"] == []
    assert sid not in agent_mod._offline_pending
    assert sid not in agent_mod._event_confirm_pending


def test_r7_urgent_and_double_negation_not_delete(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    for text in ("第二个不要急着删除，改到后天", "第二个不删除也不修改"):
        sid = "r7_complex_negation_" + str(abs(hash(text)))
        _seed_events(sid)
        action = ds_mod.apply_context(text, sid)
        if "改到" in text:
            assert action.allowed_write_tools == frozenset({"update_event"})
        else:
            assert action.reply and "不会" in action.reply
        _install_chat(monkeypatch, [
            _resp(calls=[_tc("delete_event", {"event_id": "e2"}, "wrong")]),
            _resp(content="请确认删除"),
        ])
        _run(text, sid)
        assert [c for c in calls if c[0] in ("update_event", "delete_event")] == []
        assert sid not in agent_mod._event_confirm_pending


def test_r7_multiple_index_targets_require_split(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "r7_two_index_targets"
    _seed_events(sid)
    result = _run("第二个不删除，第三个改到后天", sid)
    assert "分开说明" in result["reply"]
    assert calls == []
    assert sid not in agent_mod._event_confirm_pending


def test_r8_coordinated_second_and_third_targets_require_split():
    assert ds_mod._COORDINATED_INDEX_RE.search("第二和第三个都删除")
    sid = "r8_coordinated_targets"
    _seed_events(sid)
    action = ds_mod.apply_context("第二和第三个都删除", sid)
    assert action.reply and "分开说明" in action.reply
    assert action.allowed_write_tools is None


@pytest.mark.parametrize("text", [
    "删除第二个相片", "删除第二个PDF", "删除第二个安装包",
    "删除第二个邮件", "把照片删除", "将视频删除",
    "删除第二个PPT", "删除第二个Word", "删除第二个Excel", "删除第二个短信",
])
def test_r7_more_file_objects_have_no_calendar_write_permission(text):
    sid = "r7_more_file_objects_" + str(abs(hash(text)))
    _seed_events(sid)
    action = ds_mod.apply_context(text, sid)
    assert action.allowed_write_tools == frozenset()
    assert action.rewritten is False


@pytest.mark.parametrize("text", [
    "先别创建2026年12月26日下午四点的会议",
    "我真的非常不希望你在这个时候帮我创建2026年12月26日下午五点的会议",
    "不要创建明天下午三点的会议，明天再处理",
    "不准创建明天下午三点的会议",
    "不要创建去北京的火车提醒",
    "不可以创建明天下午四点的会议",
    "请勿创建明天下午五点的会议",
    "我不允许你创建明天下午三点的会议",
    "暂缓创建明天下午四点的会议",
    "推迟创建明天下午五点的会议",
    "do not create the meeting tomorrow",
    "don't create the meeting tomorrow",
])
def test_r11_negative_create_with_details_never_reaches_model(
    monkeypatch, _no_cloud_or_local, text
):
    calls = _no_cloud_or_local
    sid = "r11_negative_create_" + str(abs(hash(text)))
    _install_chat(monkeypatch, [])
    result = _run(text, sid)
    assert "不会创建" in result["reply"]
    assert calls == []
    assert sid not in agent_mod._offline_pending


@pytest.mark.parametrize("text,tool_name,args", [
    (
        "请查询2026年12月13日武汉到北京的火车，只看结果，不要创建日程",
        "query_trains",
        {"from_station": "武汉", "to_station": "北京", "start_date": "2026-12-13"},
    ),
    (
        "查一下明天武汉到上海的机票，不要创建日程",
        "query_flights",
        {"from_city": "武汉", "to_city": "上海", "date": "2026-12-13"},
    ),
    (
        "query trains from Wuhan to Beijing tomorrow; do not create an event",
        "query_trains",
        {"from_station": "Wuhan", "to_station": "Beijing", "start_date": "2026-12-13"},
    ),
])
def test_readonly_query_with_no_create_clause_is_not_cancelled(
    monkeypatch, _no_cloud_or_local, text, tool_name, args
):
    calls = _no_cloud_or_local
    sid = "final_readonly_query_with_negation_" + str(abs(hash(text)))
    _install_chat(monkeypatch, [
        _resp(calls=[_tc(tool_name, args)]),
        _resp(content="这是查询结果，未创建日程。"),
    ])
    result = _run(text, sid)
    assert result["reply"] == "这是查询结果，未创建日程。"
    assert [name for name, _, _ in calls] == [tool_name]
    assert not [name for name, _, _ in calls if name in {"create_event", "update_event", "delete_event"}]


@pytest.mark.parametrize("text", [
    "不要忘记创建明天下午三点的会议",
    "别忘了创建明天下午三点的会议",
    "don't forget to create a meeting tomorrow afternoon",
    "do not forget to create a reminder tomorrow morning",
])
def test_r12_double_negative_reminder_is_not_cancelled(monkeypatch, _no_cloud_or_local, text):
    sid = "r12_double_negative_" + str(abs(hash(text)))
    _install_chat(monkeypatch, [_resp(content="请补充会议标题")])
    result = _run(text, sid)
    assert result["reply"] == "请补充会议标题"
    assert sid not in agent_mod._offline_pending


# ── 最终交付验收：云端新增同样必须确认，参数变化不得复用令牌 ──────────

CREATE_DATE = (date.today() + timedelta(days=1)).isoformat()
CREATE_ARGS = {
    "title": "验收测试会议",
    "event_date": CREATE_DATE,
    "event_time": "16:00",
    "reminder": True,
}
CREATE_PROMPT = f"请确认是否新增日程「验收测试会议」，时间为{CREATE_DATE} 16:00？"


def test_create_requires_explicit_confirmation_then_executes_once(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "final_create_gate_once"
    expected_prompt = CREATE_PROMPT
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("get_current_time", {})]),
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="模型自由发挥的确认问句"),
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="已创建。"),
    ])

    blocked = _run("别忘了创建明天下午四点的验收测试会议", sid)
    assert blocked["reply"] == expected_prompt
    assert [c for c in calls if c[0] == "create_event"] == []
    pending = agent_mod._event_confirm_pending[sid]
    assert pending["tool"] == "create_event"
    assert pending["confirmation_prompt"] == expected_prompt

    confirmed = _run("确认", sid)
    assert confirmed["reply"] == "已创建。"
    created = [c for c in calls if c[0] == "create_event"]
    assert len(created) == 1
    assert created[0][1] == CREATE_ARGS
    assert sid not in agent_mod._event_confirm_pending

    _run("确认", sid)
    assert len([c for c in calls if c[0] == "create_event"]) == 1


def test_create_confirmation_accepts_natural_demonstrative_wording(
    monkeypatch, _no_cloud_or_local
):
    """真实云端实测：“确认新增这条日程”不能被当成缺日期的新创建。"""
    calls = _no_cloud_or_local
    sid = "final_create_gate_demonstrative"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content=CREATE_PROMPT),
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="已创建。"),
    ])

    blocked = _run("明天下午四点创建验收测试会议", sid)
    assert "请确认是否新增日程" in blocked["reply"]
    confirmed = _run("确认新增这条日程", sid)

    assert confirmed["reply"] == "已创建。"
    assert len([c for c in calls if c[0] == "create_event"]) == 1
    assert sid not in agent_mod._event_confirm_pending
    assert not agent_mod._affirmative_only("确认新增这条日程，时间改到明天")
    assert not agent_mod._affirmative_only("确认新增并查询今天的日程")


def test_same_turn_duplicate_create_consumed_once(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "final_create_gate_duplicate"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", CREATE_ARGS, "a")]),
        _resp(content="请确认新增。"),
        _resp(calls=[
            _tc("create_event", CREATE_ARGS, "b"),
            _tc("create_event", CREATE_ARGS, "c"),
        ]),
        _resp(content="已创建。"),
    ])
    _run("明天下午四点创建验收测试会议", sid)
    _run("确认", sid)
    assert len([c for c in calls if c[0] == "create_event"]) == 1


@pytest.mark.parametrize("changed", [
    {"title": "被模型改掉的标题"},
    {"event_date": (date.today() + timedelta(days=2)).isoformat()},
    {"event_time": "17:00"},
    {"force": True},
])
def test_create_token_does_not_authorize_changed_arguments(
    monkeypatch, _no_cloud_or_local, changed
):
    calls = _no_cloud_or_local
    sid = "final_create_gate_changed_" + str(abs(hash(json.dumps(changed, sort_keys=True))))
    mutated = {**CREATE_ARGS, **changed}
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="请确认新增。"),
        _resp(calls=[_tc("create_event", mutated)]),
        _resp(content="目标变了，需要重新确认。"),
    ])
    first = _run("明天下午四点创建验收测试会议", sid)
    assert "请确认是否新增日程" in first["reply"]
    second = _run("确认", sid)
    assert second["reply"] == "操作未获明确授权，未执行；请重新给出包含具体目标和内容的指令。"
    assert [c for c in calls if c[0] == "create_event"] == []


def test_create_conflict_requires_explicit_force_and_never_reports_success(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "final_create_conflict_force"

    def conflict_then_create(name, args, session_id):
        calls.append((name, dict(args or {}), session_id))
        if name == "create_event" and not args.get("force"):
            return json.dumps({
                "ok": True,
                "data": {"conflict": True, "message": "该时段已有安排"},
            }, ensure_ascii=False)
        return json.dumps({"ok": True, "data": {"id": 88, **args}}, ensure_ascii=False)

    monkeypatch.setattr(agent_mod, "execute_tool", conflict_then_create)
    forced_args = {**CREATE_ARGS, "force": True}
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="模型自由发挥"),
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="已创建"),
        _resp(calls=[_tc("create_event", forced_args)]),
        _resp(content="已强制创建"),
    ])
    first = _run("明天下午四点创建验收测试会议", sid)
    assert "请确认是否新增日程" in first["reply"]
    assert first["event_changes"] == []

    conflict = _run("确认", sid)
    assert conflict["reply"].startswith("该时段已有安排，尚未新增。")
    assert "仍要强制新增" in conflict["reply"]
    assert conflict["event_changes"] == []
    assert len([c for c in calls if c[0] == "create_event" and c[1].get("force")]) == 0

    second = _run("确认强制创建", sid)
    assert second["reply"] == "已强制创建"
    forced = [c for c in calls if c[0] == "create_event" and c[1].get("force")]
    assert len(forced) == 1
    assert forced[0][1] == forced_args
    assert len(second["event_changes"]) == 1


def test_cancel_after_create_confirmation_never_writes(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "final_create_gate_cancel"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="请确认新增。"),
        _resp(calls=[_tc("create_event", CREATE_ARGS)]),
        _resp(content="不应执行"),
    ])
    _run("明天下午四点创建验收测试会议", sid)
    result = _run("不创建", sid)
    assert [c for c in calls if c[0] == "create_event"] == []
    assert sid not in agent_mod._event_confirm_pending
    assert "未执行" in result["reply"] or "取消" in result["reply"]


def test_unspecified_past_date_guard_allows_explicit_history():
    from datetime import date
    today = date(2026, 12, 12)
    args = {"event_date": "2021-12-15"}
    assert agent_mod._suspicious_unspecified_past_date(
        "创建12月15日上午11点20分的会议", "create_event", args, today
    ) is True
    assert agent_mod._suspicious_unspecified_past_date(
        "创建2021年12月15日上午11点20分的会议", "create_event", args, today
    ) is False
    assert agent_mod._suspicious_unspecified_past_date(
        "补录昨天的会议", "create_event", {"event_date": "2026-12-11"}, today
    ) is False
    assert agent_mod._suspicious_unspecified_past_date(
        "创建2026-12-15的会议", "create_event", {"event_date": "2026-12-15"}, today
    ) is False


def test_unspecified_past_date_blocks_before_confirmation_or_execution(
    monkeypatch, _no_cloud_or_local
):
    calls = _no_cloud_or_local
    sid = "final_suspicious_past_date"
    _install_chat(monkeypatch, [
        _resp(calls=[_tc("create_event", {
            **CREATE_ARGS, "event_date": "2021-12-15", "event_time": "11:20",
        })]),
        _resp(content="已创建"),
    ])
    result = _run("创建12月15日上午11点20分的界面回写验收会议", sid)
    assert "年份没有说清楚" in result["reply"]
    assert result["event_changes"] == []
    assert calls == []
    assert sid not in agent_mod._event_confirm_pending


def test_r11_confirm_yixia_without_pending_is_noop(monkeypatch, _no_cloud_or_local):
    calls = _no_cloud_or_local
    sid = "r11_confirm_yixia_no_pending"
    _install_chat(monkeypatch, [])
    result = _run("确认一下", sid)
    assert "没有等待确认" in result["reply"]
    assert calls == []


@pytest.mark.parametrize("text", [
    "第二第三个删除", "第二第三删除", "第二，第三个删除",
    "第二和第三删除", "第二、第三删除", "第2和第3删除",
    "第二第三个都删除", "第二和第三个都删除",
    "delete item two and three calendar events",
    "delete the second and third events",
])
def test_r11_all_coordinated_target_forms_require_split(text):
    sid = "r11_coord_" + str(abs(hash(text)))
    _seed_events(sid)
    action = ds_mod.apply_context(text, sid)
    assert action.reply and "分开说明" in action.reply, text
    assert action.allowed_write_tools is None, text


@pytest.mark.parametrize("text", ["第一个", "第一个吧", "第一个谢谢"])
def test_r11_bare_schedule_index_does_not_arm_update(text):
    sid = "r11_bare_schedule_" + str(abs(hash(text)))
    _seed_events(sid)
    action = ds_mod.apply_context(text, sid)
    assert action.allowed_write_tools == frozenset()
    assert "做什么" in action.reply


@pytest.mark.parametrize("text", ["第一个", "第一个吧", "第一个谢谢"])
def test_r11_bare_trip_index_is_booking_not_update(text):
    sid = "r11_bare_trip_" + str(abs(hash(text)))
    ds_mod.record_results(sid, "query_trains", [
        {"train_no": "G71", "depart_time": "09:00"},
        {"train_no": "G79", "depart_time": "10:00"},
    ])
    action = ds_mod.apply_context(text, sid)
    assert action.allowed_write_tools == frozenset()
    assert "预订第1项" in action.text and "G71" in action.text
    assert "修改日程" not in action.text

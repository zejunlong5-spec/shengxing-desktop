"""Task 2 / AC-9 —— 云端不可用时的确定性离线路径测试。

覆盖 TR-2.1（禁用云端后查询与完整新增成功，chat 调用 0 次）与
TR-2.2（缺槽/无法识别/取消确认边界；写操作未确认不执行）。

所有工具调用都 patch 成假实现，不碰真实 calendar.db；session 用随机 id。
"""
from __future__ import annotations

import json
import uuid

import pytest

import agent.agent as A


class FakeToolBox:
    """记录 execute_tool 调用并返回可控 JSON。"""

    def __init__(self):
        self.calls = []
        self.events = []

    def __call__(self, name, args, session_id=""):
        self.calls.append((name, dict(args), session_id))
        if name == "query_events":
            return json.dumps({"ok": True, "data": []}, ensure_ascii=False)
        if name == "query_weather":
            return json.dumps({"ok": True, "data": {
                "condition": "晴", "temperature": 20}}, ensure_ascii=False)
        if name == "create_event":
            ev = {"id": len(self.events) + 1, **args}
            self.events.append(ev)
            return json.dumps({"ok": True, "data": ev, "msg": "日程已创建"},
                              ensure_ascii=False)
        return json.dumps({"ok": False, "msg": f"unexpected tool {name}"},
                          ensure_ascii=False)


@pytest.fixture
def box(monkeypatch):
    b = FakeToolBox()
    monkeypatch.setattr(A, "execute_tool", b)
    # 云端判定：强制未配置
    monkeypatch.setattr(A, "_cloud_configured", lambda provider=None: False)
    # chat 一旦被调用就失败 —— 用于证明离线链路 0 次云端调用
    async def _boom(*a, **k):
        raise AssertionError("offline path must not call cloud chat")
    monkeypatch.setattr(A, "chat", _boom)
    # 关闭本地学生路由，避免网络
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "")
    return b


def _sid():
    return "offline_test_" + uuid.uuid4().hex[:10]


def test_query_schedule_no_cloud_no_chat(box):
    sid = _sid()
    res = A.asyncio.run(A.run_agent("我明天有什么安排", sid))
    assert "没有日程" in res["reply"]
    names = [c[0] for c in box.calls]
    assert "query_events" in names
    assert "create_event" not in names
    assert res["usage"] == {}


def test_create_requires_confirmation_then_executes(box):
    sid = _sid()
    res1 = A.asyncio.run(A.run_agent("明天下午三点加个会议", sid))
    assert "确认" in res1["reply"]
    assert box.events == []  # 未确认不写

    res2 = A.asyncio.run(A.run_agent("确认", sid))
    assert "已创建" in res2["reply"]
    assert len(box.events) == 1
    ev = box.events[0]
    assert ev["title"] == "会议"
    assert ev["event_date"]  # YYYY-MM-DD
    assert ev["event_time"] == "15:00"
    assert res2["event_changes"] and res2["event_changes"][0]["action"] == "create"


def test_cancel_pending_does_not_create(box):
    sid = _sid()
    A.asyncio.run(A.run_agent("明天下午三点加个会议", sid))
    assert box.events == []
    res = A.asyncio.run(A.run_agent("取消", sid))
    assert "取消" in res["reply"]
    assert box.events == []
    # 取消后再确认也不应创建
    A.asyncio.run(A.run_agent("确认", sid))
    assert box.events == []


def test_missing_slots_asks_and_never_creates(box):
    sid = _sid()
    res = A.asyncio.run(A.run_agent("加个会议", sid))
    assert "还需要" in res["reply"]
    assert box.events == []
    assert not any(c[0] == "create_event" for c in box.calls)


def test_period_then_clock_keeps_title_and_zero_create_before_confirmation(box):
    """I-3：帮我加个会 → 明天下午 → 三点；齐槽前零 create，确认后才写入。"""
    sid = _sid()
    res1 = A.asyncio.run(A.run_agent("帮我加个会", sid))
    assert "日期" in res1["reply"] and "时间" in res1["reply"]
    assert box.events == []

    res2 = A.asyncio.run(A.run_agent("明天下午", sid))
    assert "时间" in res2["reply"]
    assert box.events == []

    res3 = A.asyncio.run(A.run_agent("三点", sid))
    assert "确认" in res3["reply"]
    assert box.events == []
    assert not any(c[0] == "create_event" for c in box.calls)

    A.asyncio.run(A.run_agent("确认", sid))
    assert len(box.events) == 1
    ev = box.events[0]
    assert ev["title"] == "会"
    assert ev["event_time"] == "15:00"
    assert ev["event_date"]


def test_unrecognized_gives_explicit_failure(box):
    sid = _sid()
    res = A.asyncio.run(A.run_agent("给我讲个关于宇宙边界的冷知识", sid))
    assert "无法离线" in res["reply"] or "暂时无法" in res["reply"]
    assert box.calls == []


def test_confirm_gate_false_creates_directly(box):
    sid = _sid()
    res = A.asyncio.run(A.run_agent(
        "明天上午九点半提醒我给妈妈打电话", sid, confirm_gate=False))
    assert "已创建" in res["reply"]
    assert len(box.events) == 1
    assert box.events[0]["event_time"] == "09:30"
    assert "妈妈" in box.events[0]["title"]


def test_weather_fast_path_still_works_offline(box):
    sid = _sid()
    res = A.asyncio.run(A.run_agent("北京天气怎么样", sid))
    assert "北京" in res["reply"]
    assert any(c[0] == "query_weather" for c in box.calls)


def test_weather_without_city_uses_session_location(box, monkeypatch):
    monkeypatch.setattr("agent.map_tools.get_city", lambda lat, lon: "武汉")
    sid = _sid()
    res = A.asyncio.run(A.run_agent(
        "今天看天气怎么样", sid,
        location={"lat": 30.5928, "lon": 114.3055},
    ))
    weather_calls = [c for c in box.calls if c[0] == "query_weather"]
    assert weather_calls and weather_calls[0][1]["city"] == "武汉"
    assert "武汉" in res["reply"]
    assert not any(c[0] == "query_events" for c in box.calls)


def test_weather_without_city_or_location_does_not_query_schedule(box):
    sid = _sid()
    A.asyncio.run(A.run_agent("今天天气怎么样", sid))
    assert not any(c[0] == "query_events" for c in box.calls)


def test_weather_priority_keeps_explicit_city(box):
    sid = _sid()
    A.asyncio.run(A.run_agent("今天看北京天气怎么样", sid))
    weather_calls = [c for c in box.calls if c[0] == "query_weather"]
    assert weather_calls and weather_calls[0][1]["city"] == "北京"
    assert not any(c[0] == "query_events" for c in box.calls)

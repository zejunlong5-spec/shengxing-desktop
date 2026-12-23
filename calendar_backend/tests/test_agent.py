"""agent 层测试：纯函数 + mock LLM 后跑通 run_agent（不联网）。"""
import json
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


@pytest.fixture
def _train_stations_for_restore():
    from db import get_db

    rows = [
        ("南京", "南京", "NJH"),
        ("南京", "南京南", "NKH"),
        ("武汉", "武汉", "WHN"),
        ("武汉", "武汉东", "LFN"),
        ("上海", "上海", "SHH"),
        ("上海", "上海虹桥", "AOH"),
        ("北京", "北京", "BJP"),
        ("北京", "北京南", "VNP"),
    ]
    codes = [r[2] for r in rows]
    placeholders = ",".join("?" for _ in codes)
    with get_db() as conn:
        conn.execute(f"DELETE FROM stations WHERE station_code IN ({placeholders})", codes)
        conn.executemany(
            "INSERT INTO stations(city,station_name,station_code,station_type,country,priority) "
            "VALUES (?,?,?,'train','中国',10)",
            rows,
        )
    yield
    with get_db() as conn:
        conn.execute(f"DELETE FROM stations WHERE station_code IN ({placeholders})", codes)


def test_explicit_train_query_extracts_tomorrow_route_and_period():
    args = agent_mod._explicit_train_query(
        "我想点明天早上武汉到昆明的火车票",
        cities=["武汉", "昆明", "北京", "上海"],
    )
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert args == {
        "from_station": "武汉",
        "to_station": "昆明",
        "start_date": tomorrow,
        "end_date": tomorrow,
        "departure_time": "上午",
    }


@pytest.mark.parametrize("text", [
    "帮我查一下火车票",
    "明天武汉的天气怎么样",
    "明天武汉到昆明的火车票已经买好了",
    "后天去上海的车票",
])
def test_explicit_train_query_rejects_incomplete_or_non_query(text):
    assert agent_mod._explicit_train_query(text, cities=["武汉", "昆明", "上海"]) is None


def test_contextual_train_query_uses_previous_real_origin():
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    history = [{
        "role": "assistant", "content": "",
        "tool_calls": [{
            "id": "call-1", "type": "function",
            "function": {
                "name": "query_trains",
                "arguments": json.dumps({
                    "from_station": "武汉", "to_station": "昆明",
                    "start_date": "2026-12-14",
                }),
            },
        }],
    }]
    args = agent_mod._contextual_train_query(
        "我想点明天早上看到贵阳的火车票。我输完了", history,
        cities=["武汉", "昆明", "贵阳"],
    )
    assert args["from_station"] == "武汉"
    assert args["to_station"] == "贵阳"
    assert args["start_date"] == tomorrow
    assert args["departure_time"] == "上午"
    assert agent_mod._contextual_train_query("明天到贵阳的火车票", []) is None


def test_direct_train_reply_uses_only_real_rows_and_includes_link():
    link = "https://kyfw.12306.cn/otn/leftTicket/init?date=2026-12-14"
    output = json.dumps({"ok": True, "data": {
        "from_display": "武汉", "to_display": "贵阳",
        "total_count": 8, "available_count": 8, "returned_count": 1,
        "days": [{"date": "2026-12-14", "trains": [{
            "train_no": "D3552", "from_station": "武汉", "to_station": "贵阳北",
            "depart_time": "06:48", "arrive_time": "14:48", "duration": "08:00",
            "seats": {"二等座": "有"}, "deeplink": link,
        }]}],
    }}, ensure_ascii=False)
    reply = agent_mod._direct_train_reply([output])
    assert "D3552" in reply and "06:48" in reply and link in reply
    assert "是吗" not in reply and "请稍等" not in reply and "查询中" not in reply
    assert "还没有代订" in reply


def test_direct_train_reply_empty_does_not_invent_history_trains():
    output = json.dumps({"ok": True, "data": {
        "from_display": "武汉", "to_display": "贵阳", "total_count": 0,
        "days": [{"date": "2026-12-14", "trains": []}],
    }}, ensure_ascii=False)
    reply = agent_mod._direct_train_reply([output])
    assert "没有查到" in reply
    assert "D3552" not in reply and "06:48" not in reply


def test_restore_explicit_train_stations_nanjing_wuhan(_train_stations_for_restore):
    """「南京站/武汉东」被 LLM 简化成城市后，必须还原，避免默认成南京南/武汉。"""
    args = {"from_station": "南京", "to_station": "武汉", "date": "2026-12-12"}
    out = agent_mod._restore_explicit_train_stations(
        "查明天从南京站到武汉东的火车票", args
    )
    assert out["from_station"] == "南京站"
    assert out["to_station"] == "武汉东"
    assert out["date"] == "2026-12-12"  # 其它字段不动


def test_restore_explicit_train_stations_keeps_city_default(_train_stations_for_restore):
    """用户只说城市时不应改动，保留城市默认枢纽。"""
    args = {"from_station": "南京", "to_station": "武汉"}
    out = agent_mod._restore_explicit_train_stations("查明天南京到武汉的火车", args)
    assert out == args


def test_restore_explicit_train_stations_prefers_spoken_over_llm_specific(_train_stations_for_restore):
    """用户明确说「南京站」时，即使 LLM 传了同城的南京南也要以原话为准。"""
    args = {"from_station": "南京南", "to_station": "武汉"}
    out = agent_mod._restore_explicit_train_stations(
        "查明天从南京站到武汉东的火车票", args
    )
    assert out["from_station"] == "南京站"
    assert out["to_station"] == "武汉东"


def test_restore_explicit_train_stations_keeps_llm_when_city_only(_train_stations_for_restore):
    """用户只说城市、未指定具体站时，保留 LLM 的选择（如南京南）。"""
    args = {"from_station": "南京南", "to_station": "武汉"}
    out = agent_mod._restore_explicit_train_stations("南京到武汉", args)
    assert out == args


def test_query_trains_date_alias_is_single_day(monkeypatch):
    """LLM 常传 date；必须映射为 start=end，不能退化成今天起 7 天。"""
    travel_date = (date.today() + timedelta(days=1)).isoformat()
    captured = {}

    def fake_query(from_station, to_station, start_date, end_date, **kw):
        captured.update(start=start_date, end=end_date)
        return {"method": "live", "days": []}

    import agenda.train_query as tq
    monkeypatch.setattr(tq, "query_trains", fake_query)
    from agent.tools import _query_trains

    _query_trains({
        "from_station": "南京", "to_station": "武汉",
        "date": travel_date,
    })
    assert captured == {"start": travel_date, "end": travel_date}


def test_query_trains_start_date_without_end_is_single_day(monkeypatch):
    travel_date = (date.today() + timedelta(days=1)).isoformat()
    captured = {}

    def fake_query(from_station, to_station, start_date, end_date, **kw):
        captured.update(start=start_date, end=end_date)
        return {"method": "live", "days": []}

    import agenda.train_query as tq
    monkeypatch.setattr(tq, "query_trains", fake_query)
    from agent.tools import _query_trains

    _query_trains({
        "from_station": "南京", "to_station": "武汉",
        "start_date": travel_date,
    })
    assert captured == {"start": travel_date, "end": travel_date}


def test_query_trains_provider_failure_is_not_empty_result(monkeypatch):
    travel_date = (date.today() + timedelta(days=1)).isoformat()

    def fake_query(from_station, to_station, start_date, end_date, **kw):
        return {
            "method": "fallback",
            "status": "query_failed",
            "hint": "12306 查询失败，未能确认是否有车次",
            "days": [],
        }

    import agenda.train_query as tq
    monkeypatch.setattr(tq, "query_trains", fake_query)
    from agent.tools import _query_trains

    result = json.loads(_query_trains({
        "from_station": "南京", "to_station": "武汉", "date": travel_date,
    }))
    assert result["ok"] is False
    assert "未能确认" in result["msg"]


def test_query_trains_without_date_does_not_default_to_seven_days(monkeypatch):
    import agenda.train_query as tq
    from agent.tools import _query_trains

    def fail_query(*args, **kwargs):
        raise AssertionError("missing date must not call 12306")

    monkeypatch.setattr(tq, "query_trains", fail_query)
    result = json.loads(_query_trains({"from_station": "武汉", "to_station": "贵阳"}))
    assert result["ok"] is False
    assert "缺少出发日期" in result["msg"]


# ── run_agent（mock LLM，不联网）────────────────────────────────────

def _make_fake_chat(reply="测试回复", usage=None):
    async def fake_chat(history, **kw):
        return LLMResponse(content=reply, tool_calls=[], usage=usage or {})
    return fake_chat


def test_schedule_fast_path_count_is_not_wrapped_as_pause_marker(monkeypatch):
    from types import SimpleNamespace

    hit = SimpleNamespace(intent="QuerySchedule", slots={"day": "明天"})
    monkeypatch.setattr("intent_parser.parse", lambda text: hit)
    monkeypatch.setattr(agent_mod, "execute_tool", lambda name, args, sid: json.dumps({
        "ok": True,
        "data": [{"event_time": "07:00", "title": "起床"}],
    }, ensure_ascii=False))

    result = agent_mod._try_fast_path("明天有什么日程", "schedule-count-speech")

    assert result is not None
    assert result["reply"].startswith("明天有1项日程：")
    assert "【1】" not in result["reply"]
    assert "【起床】" in result["reply"]


def test_relative_day_and_clock_semantics_after_midnight():
    from datetime import date, timedelta

    today = date.today()
    assert agent_mod._day_to_date("今晚") == today.isoformat()
    assert agent_mod._day_to_date("今夜") == today.isoformat()
    assert agent_mod._day_to_date("今早") == today.isoformat()
    assert agent_mod._day_to_date("明晚") == (today + timedelta(days=1)).isoformat()
    assert agent_mod._day_to_date("明早") == (today + timedelta(days=1)).isoformat()
    assert agent_mod._clock_to_hhmm("今晚八点") == "20:00"
    assert agent_mod._clock_to_hhmm("明晚八点") == "20:00"
    assert agent_mod._clock_to_hhmm("今早七点") == "07:00"
    assert agent_mod._clock_to_hhmm("明早七点") == "07:00"


@pytest.mark.asyncio
async def test_tonight_reminder_receives_explicit_date_and_time_without_clarification(monkeypatch):
    sid = "agent_tonight_reminder_sid"
    agent_mod.reset_session(sid)
    from agent import dialogue_state
    dialogue_state.clear(sid)
    seen = []

    async def fake_chat(history, **kw):
        seen.append(history[-1]["content"])
        return LLMResponse(content="好的，今晚八点提醒你吃药。", tool_calls=[], usage={})

    monkeypatch.setattr(agent_mod, "chat", fake_chat)
    # CI 无本地 .env：需有 Key 才走云端(mock)路径，否则落入离线确定性路径
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")

    result = await agent_mod.run_agent("提醒我今晚八点吃药", sid)

    assert result["reply"] == "好的，今晚八点提醒你吃药。"
    assert seen == ["今天20:00提醒我吃药。"]
    assert "还需要你告诉我日期" not in result["reply"]


@pytest.mark.asyncio
async def test_run_agent_returns_reply_and_persists_history(monkeypatch):
    sid = "agent_run_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(agent_mod, "chat", _make_fake_chat("你好，世界"))
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env

    result = await agent_mod.run_agent("测试消息", sid)

    assert result["reply"] == "你好，世界"
    assert result["session_id"] == sid
    assert isinstance(result["steps"], list)
    hist = agent_mod._get_history(sid)
    assert any(m["role"] == "user" and m["content"] == "测试消息" for m in hist)
    assert hist[-1]["role"] == "assistant"
    assert hist[-1]["content"] == "你好，世界"


def test_direct_flight_reply_uses_current_flight_not_train_history():
    output = json.dumps({"ok": True, "data": {
        "from_city": "武汉天河机场", "to_city": "成都天府机场",
        "date": "2026-12-15", "total_count": 1,
        "ctrip_url": "https://flights.ctrip.com/online/list/oneway-wuh-tfu?depdate=2026-12-15",
        "flights": [{
            "flightno": "MU2601", "airline": "东航", "depart_time": "08:00",
            "arrive_time": "10:00", "from": "WUH", "to": "TFU", "price": "500",
        }],
    }}, ensure_ascii=False)
    reply = agent_mod._direct_flight_reply([output], "上午")
    assert "MU2601" in reply and "WUH→TFU" in reply and "12306" not in reply
    assert "昆明" not in reply and "G1525" not in reply
    assert "flights.ctrip.com" in reply and "没有预订" in reply


def test_flight_request_replaces_train_confirmation():
    reply = agent_mod._wrong_domain_trip_reply(
        "我想订明天早上武汉天河机场到成都天府机场的机票",
        "好的，您需要查询的是明天早上从武汉到昆明的火车票，对吗？", [],
    )
    assert "机票" in reply and "火车票" in reply
    assert "武汉到昆明" not in reply


@pytest.mark.asyncio
async def test_explicit_flight_query_runs_flight_tool_without_llm(monkeypatch):
    sid = "agent_explicit_flight_sid"
    agent_mod.reset_session(sid)
    calls = []
    monkeypatch.setattr(agent_mod, "_explicit_flight_query", lambda text: {
        "from_city": "武汉天河机场", "to_city": "成都天府机场", "date": "2026-12-15",
    })

    def fake_execute(name, args, session_id):
        calls.append((name, args))
        return json.dumps({"ok": True, "data": {
            "from_city": args["from_city"], "to_city": args["to_city"], "date": args["date"],
            "total_count": 0, "flights": [], "ctrip_url": "https://flights.ctrip.com/test",
        }}, ensure_ascii=False)

    async def unexpected_chat(*args, **kwargs):
        raise AssertionError("direct flight query must not need a second LLM call")

    monkeypatch.setattr(agent_mod, "execute_tool", fake_execute)
    monkeypatch.setattr(agent_mod, "chat", unexpected_chat)
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env：显式查票路径在云端检查之后
    result = await agent_mod.run_agent("明天早上武汉天河到成都天府的机票", sid)
    assert calls[0][0] == "query_flights"
    assert calls[0][1]["to_city"] == "成都天府机场"
    assert "没有查到" in result["reply"]


@pytest.mark.asyncio
async def test_explicit_train_query_runs_tool_before_llm(monkeypatch):
    sid = "agent_explicit_train_sid"
    agent_mod.reset_session(sid)
    calls = []
    monkeypatch.setattr(
        agent_mod, "_explicit_train_query",
        lambda text: {
            "from_station": "武汉", "to_station": "昆明",
            "start_date": "2026-12-14", "end_date": "2026-12-14",
            "departure_time": "上午",
        },
    )

    def fake_execute(name, args, session_id):
        calls.append((name, args))
        return json.dumps({"ok": True, "data": {
            "from_display": "武汉", "to_display": "昆明", "days": [],
        }}, ensure_ascii=False)

    async def fake_chat(history, **kwargs):
        calls.append(("llm", {}))
        return LLMResponse(content="不应在直连查票中调用", tool_calls=[], usage={})

    monkeypatch.setattr(agent_mod, "execute_tool", fake_execute)
    monkeypatch.setattr(agent_mod, "chat", fake_chat)
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env：显式查票路径在云端检查之后
    result = await agent_mod.run_agent("明天早上武汉到昆明的火车票", sid)

    assert calls == [("query_trains", calls[0][1])]
    assert calls[0][1]["start_date"] == "2026-12-14"
    assert calls[0][1]["departure_time"] == "上午"
    assert "没有查到可预订" in result["reply"]
    agent_mod.reset_session(sid)


@pytest.mark.asyncio
async def test_run_agent_accumulates_usage(monkeypatch):
    sid = "agent_usage_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(
        agent_mod, "chat", _make_fake_chat(usage={"total_tokens": 42, "prompt_tokens": 10})
    )
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env
    result = await agent_mod.run_agent("hi", sid)
    assert result["usage"].get("total_tokens") == 42


@pytest.mark.asyncio
async def test_run_agent_handles_location_without_crash(monkeypatch):
    sid = "agent_loc_sid"
    agent_mod.reset_session(sid)
    monkeypatch.setattr(agent_mod, "chat", _make_fake_chat("收到定位"))
    monkeypatch.setenv("ZHIPU_API_KEY", "test-key")  # CI 无 .env
    result = await agent_mod.run_agent(
        "附近有什么", sid, location={"lat": 30.5, "lon": 114.3}
    )
    assert result["reply"] == "收到定位"

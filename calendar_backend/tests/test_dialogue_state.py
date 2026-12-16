"""多轮对话上下文状态测试（spec Task 1 / FR-1）。

覆盖：
- AC-1 出行槽位继承：多轮修正只更新变动槽位，已确认槽位保留
- AC-2 缺槽补全：缺日期/时间只追问缺失项，回答后合并生成完整请求
- AC-3 序号指代：查询后用「第N个」改/删/订，定位最近结果第 N 项
- AC-4 不破坏现有对话：普通对话透传、新会话不串台、取消清空、过期清空
- TR-1.2 并发安全：多线程同会话读写不崩溃
"""
import threading
import time

from agent import dialogue_state as ds


def _run(sid, text):
    a = ds.apply_context(text, sid)
    return a


# ── AC-1 出行槽位继承 ──────────────────────────────────────────────

def test_trip_slot_inheritance_three_turns():
    sid = "ac1_trip"
    ds.clear(sid)
    # 轮1：建立上下文，原文透传，槽位已记录
    a = _run(sid, "查明天去北京的火车")
    assert a.rewritten is False
    snap = ds.get_state(sid)
    assert snap["slots"]["to_city"] == "北京"
    assert snap["slots"]["date"] == "明天"
    assert snap["slots"]["mode"] == "火车"

    # 轮2：改车型 → 目的地/日期保留，mode 更新，文本改写
    a = _run(sid, "改成高铁")
    assert a.rewritten is True
    assert "北京" in a.text and "高铁" in a.text
    assert ds.get_state(sid)["slots"]["mode"] == "高铁"

    # 轮3：改日期 → 目的地/车型保留
    a = _run(sid, "后天的")
    assert a.rewritten is True
    assert "北京" in a.text and "后天" in a.text and "高铁" in a.text
    assert ds.get_state(sid)["slots"]["date"] == "后天"

    # 轮4：加时段 → 全部保留
    a = _run(sid, "有没有晚上出发的")
    assert a.rewritten is True
    assert "北京" in a.text and "后天" in a.text and "高铁" in a.text
    assert "晚上" in a.text


def test_trip_inheritance_from_to_full():
    sid = "ac1_ft"
    ds.clear(sid)
    _run(sid, "查后天从武汉到成都的机票")
    snap = ds.get_state(sid)
    assert snap["slots"]["from_city"] == "武汉"
    assert snap["slots"]["to_city"] == "成都"
    a = _run(sid, "改成高铁")
    assert "武汉" in a.text and "成都" in a.text and "高铁" in a.text


# ── AC-2 缺槽补全 ──────────────────────────────────────────────────

def test_schedule_create_asks_for_missing_slots():
    sid = "ac2_missing"
    ds.clear(sid)
    a = _run(sid, "帮我加个会")
    assert a.reply is not None          # 缺槽直接追问，不调下游
    assert "日期" in a.reply and "时间" in a.reply
    snap = ds.get_state(sid)
    assert snap["pending_missing"] == ["date", "time"]


def test_natural_create_confirmation_is_not_treated_as_new_missing_slots():
    sid = "ac2_confirmation_passthrough"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    before = ds.get_state(sid)
    a = _run(sid, "确认新增这条日程")
    assert a.reply is None
    assert a.text == "确认新增这条日程"
    assert a.reset_pending is False
    assert ds.get_state(sid) == before


def test_schedule_create_merges_answer_and_rewrites():
    sid = "ac2_merge"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    a = _run(sid, "明天下午3点")
    assert a.reply is None             # 齐槽，不再追问
    assert a.rewritten is True
    assert "明天" in a.text and "15:00" in a.text or "03:00" in a.text
    assert ds.get_state(sid)["pending_missing"] == []


def test_schedule_create_partial_answer_keeps_asking():
    sid = "ac2_partial"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    a = _run(sid, "明天")               # 只答了日期，还缺时间
    assert a.reply is not None
    assert "时间" in a.reply


def test_schedule_period_without_clock_still_asks_for_time():
    """I-3：明天下午只是时段，不能当成具体时间导致提前结束追问。"""
    sid = "i3_period"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    a = _run(sid, "明天下午")
    assert a.reply is not None
    assert "时间" in a.reply
    snap = ds.get_state(sid)
    assert snap["slots"]["date"] == "明天"
    assert snap["slots"]["period"] == "下午"
    assert "time" not in snap["slots"]
    assert snap["pending_missing"] == ["time"]

    a = _run(sid, "三点")
    assert a.reply is None
    assert a.rewritten is True
    assert a.text == "明天15:00加个会。"
    snap = ds.get_state(sid)
    assert snap["slots"]["title"] == "会"
    assert snap["slots"]["time"] == "15:00"
    assert snap["pending_missing"] == []


def test_schedule_chinese_clock_half_past_inherits_period():
    sid = "i3_half"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    _run(sid, "明天晚上")
    a = _run(sid, "九点半")
    assert a.text == "明天21:30加个会。"


def test_schedule_clock_before_period_is_normalized_later():
    sid = "i3_reverse"
    ds.clear(sid)
    _run(sid, "帮我加个会")
    a = _run(sid, "三点")  # 仍缺日期，time 先按 03:00 暂存
    assert a.reply is not None and "日期" in a.reply
    a = _run(sid, "明天下午")
    assert a.text == "明天15:00加个会。"


def test_tonight_reminder_has_date_period_and_clean_title():
    sid = "tonight_reminder_complete"
    ds.clear(sid)
    a = _run(sid, "提醒我今晚八点吃药")
    assert a.reply is None
    assert a.rewritten is True
    assert a.text == "今天20:00提醒我吃药。"
    slots = ds.get_state(sid)["slots"]
    assert slots["date"] == "今天"
    assert slots["period"] == "晚上"
    assert slots["time"] == "20:00"
    assert slots["title"] == "吃药"
    assert ds.get_state(sid)["pending_missing"] == []


def test_other_compact_relative_times_are_not_missing_dates():
    samples = {
        "提醒我今夜九点半休息": "今天21:30提醒我休息。",
        "提醒我明晚八点吃药": "明天20:00提醒我吃药。",
        "提醒我今早七点吃药": "今天07:00提醒我吃药。",
        "提醒我明早七点起床": "明天07:00提醒我起床。",
    }
    for index, (text, expected) in enumerate(samples.items()):
        sid = f"compact_relative_{index}"
        ds.clear(sid)
        a = _run(sid, text)
        assert a.reply is None, text
        assert a.text == expected, text


def test_time_parser_supports_compact_relative_days_and_chinese_clock():
    from datetime import date, timedelta
    from time_parser import _extract_explicit_time, parse_time

    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert parse_time("提醒我今晚八点吃药")[:2] == (today, "20:00")
    assert parse_time("提醒我明晚九点半休息")[:2] == (tomorrow, "21:30")
    assert parse_time("提醒我今早七点吃药")[:2] == (today, "07:00")
    # “一点不舒服 / 好一点了”不是钟点，不能凭空生成 01:00。
    assert _extract_explicit_time("我有点不舒服") is None
    assert _extract_explicit_time("今天好一点了") is None
    assert _extract_explicit_time("今天舒服一点了") is None
    assert _extract_explicit_time("我有点不舒服，今晚八点吃药") == "20:00"


def test_default_time_parser_supports_tonight_with_fixed_now():
    from datetime import datetime
    from voice_command import _default_parse_time

    now = datetime(2026, 12, 14, 18, 0)
    assert _default_parse_time("提醒我今晚八点吃药", today=now)[:2] == ("2026-12-14", "20:00")
    assert _default_parse_time("提醒我明晚八点吃药", today=now)[:2] == ("2026-12-15", "20:00")


def test_offline_reminder_slots_understand_tonight(monkeypatch):
    import json
    from datetime import date
    from intent_parser import _parse_reminder_slots
    from agent import agent as agent_mod
    from agent.agent import _clock_to_hhmm

    slots, missing = _parse_reminder_slots("提醒我今晚八点吃药")
    assert missing == []
    assert slots["date"] == "今晚"
    assert _clock_to_hhmm(slots["time"]) == "20:00"
    assert slots["title"] == "吃药"

    captured = {}

    def fake_execute(name, args, session_id):
        captured.update(args)
        return json.dumps({"ok": True, "data": dict(args, id="fake-event")}, ensure_ascii=False)

    monkeypatch.setattr(agent_mod, "execute_tool", fake_execute)
    reply, changes = agent_mod._create_offline_event(slots, "tonight-offline-create")
    assert captured == {
        "title": "吃药",
        "event_date": date.today().isoformat(),
        "event_time": "20:00",
    }
    assert "20:00" in reply and "吃药" in reply
    assert changes and changes[0]["event"]["id"] == "fake-event"


# ── AC-3 序号指代 ──────────────────────────────────────────────────

def _setup_results(sid):
    ds.clear(sid)
    _run(sid, "查明天的日程")
    ds.record_results(sid, "query_events", [
        {"event_id": "e1", "title": "项目周会", "event_time": "09:00"},
        {"event_id": "e2", "title": "客户拜访", "event_time": "14:00"},
        {"event_id": "e3", "title": "健身", "event_time": "19:00"},
    ])


def test_index_reference_modify_second():
    sid = "ac3_mod"
    _setup_results(sid)
    a = _run(sid, "把第二个改到后天")
    assert a.rewritten is True
    assert "客户拜访" in a.text and "第2项" in a.text


def test_index_reference_delete_first():
    sid = "ac3_del"
    _setup_results(sid)
    a = _run(sid, "删掉第一个")
    assert a.rewritten is True
    assert "删除" in a.text and "周会" in a.text


def test_index_reference_delete_second_before_task_reset():
    sid = "ac3_delete_second"
    _setup_results(sid)
    a = _run(sid, "删除第二个日程")
    assert a.rewritten is True
    assert "event_id=e2" in a.text and "客户拜访" in a.text
    assert [x["event_id"] for x in ds.get_state(sid)["last_results"]] == ["e1", "e2", "e3"]


def test_index_reference_out_of_range_asks_without_clearing_results():
    sid = "ac3_range"
    _setup_results(sid)
    before = ds.get_state(sid)["last_results"]
    a = _run(sid, "把第五个删了")     # 只有 3 项
    assert a.reply and "没有找到第 5 项" in a.reply
    assert a.rewritten is False
    assert ds.get_state(sid)["last_results"] == before


def test_index_reference_book_first_train():
    sid = "ac3_book"
    ds.clear(sid)
    _run(sid, "查明天去北京的高铁")
    ds.record_results(sid, "query_trains", [
        {"train_no": "G71", "depart_time": "07:00"},
        {"train_no": "G79", "depart_time": "08:00"},
    ])
    a = _run(sid, "我要第一个")
    assert a.rewritten is True
    assert "G71" in a.text


# ── AC-4 不破坏现有对话 ────────────────────────────────────────────

def test_plain_chat_passthrough():
    sid = "ac4_plain"
    ds.clear(sid)
    for text in ["今天天气怎么样", "你好", "讲个笑话", "1+1等于几"]:
        a = _run(sid, text)
        assert a.text == text
        assert a.rewritten is False
        assert a.reply is None


def test_unrelated_navigation_and_computer_commands_clear_trip_slots():
    for i, phrase in enumerate([
        "导航到天安门", "给我讲个故事", "打开计算器", "帮我截个屏", "播放音乐",
    ]):
        sid = f"ac4_switch_{i}"
        ds.clear(sid)
        _run(sid, "查明天去北京的火车")
        assert ds.get_state(sid) is not None
        action = _run(sid, phrase)
        assert action.reset_pending is True, phrase
        assert ds.get_state(sid) is None, phrase
        follow_up = _run(sid, "改成高铁")
        assert follow_up.rewritten is False, phrase
        assert "北京" not in follow_up.text, phrase


def test_new_session_does_not_leak():
    ds.clear("sess_a")
    ds.clear("sess_b")
    _run("sess_a", "查明天去北京的火车")
    # sess_b 无上下文，"改成高铁" 应透传（不继承 sess_a）
    a = _run("sess_b", "改成高铁")
    assert a.rewritten is False
    assert ds.get_state("sess_b") is None


def test_cancel_clears_context():
    sid = "ac4_cancel"
    ds.clear(sid)
    _run(sid, "查明天去北京的火车")
    assert ds.get_state(sid) is not None
    a = _run(sid, "算了")
    assert a.text == "算了"
    assert ds.get_state(sid) is None


def test_context_expires_after_ttl(monkeypatch):
    sid = "ac4_ttl"
    ds.clear(sid)
    _run(sid, "查明天去北京的火车")
    # 把 updated_at 改到 TTL 之外
    monkeypatch.setattr(ds, "_CONTEXT_TTL", 1)
    st = ds._STATES[sid]
    st.updated_at = time.time() - 10
    a = _run(sid, "改成高铁")   # 过期 → 无上下文 → 透传
    assert a.rewritten is False


# ── TR-1.2 并发安全 ────────────────────────────────────────────────

def test_concurrent_same_session_no_crash():
    sid = "ac4_concurrent"
    ds.clear(sid)
    _run(sid, "查明天去北京的火车")
    errors = []

    def worker(i):
        try:
            for _ in range(50):
                ds.apply_context("改成高铁" if i % 2 else "后天的", sid)
                ds.record_results(sid, "query_events", [
                    {"event_id": f"e{i}", "title": f"t{i}"}])
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not errors, f"并发出错: {errors[:3]}"

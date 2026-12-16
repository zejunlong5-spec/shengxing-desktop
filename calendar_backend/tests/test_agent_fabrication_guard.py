"""查票数据编造护栏测试。

背景：本系统的航班/车次数据必须来自工具实时查询，禁止模型凭训练记忆编造。
廉价模型在工具返回 0 条时可能幻觉出具体航班号/车次号/时刻。
_sanitize_fabricated_trip 是确定性防线：仅当本轮存在 0 结果查询时，检测回复中
工具结果里没有的航班/车次号（且同句带时刻），判定为编造并纠正。
有真实数据、或无时刻（用户追问/回声）、或仅链接（URL 已剥离）均不误伤。
"""
import json
from agent.agent import (
    _sanitize_unsourced_train_reply,
    _sanitize_fabricated_trip,
    _sanitize_trip_result_counts,
    _strip_empty_markdown_links,
)


def _out(tool, data, msg=""):
    return json.dumps({"ok": True, "data": data, "msg": msg}, ensure_ascii=False)


def _step(name):
    return {"tool": name, "ok": True}


FLIGHTS_EMPTY = {"flights": [], "ctrip_url": "https://flights.ctrip.com/x"}
FLIGHTS_REAL = {"flights": [
    {"flightno": "GJ8129", "depart_time": "07:40", "arrive_time": "17:20", "price": "200"},
    {"flightno": "CA8261", "depart_time": "07:50", "arrive_time": "09:55", "price": "400"},
]}
TRAINS_EMPTY = {"days": []}


# ── 应被纠正（漏判防线）──────────────────────────────────────────────

def test_fabricated_flight_when_empty_is_corrected():
    out = _sanitize_fabricated_trip(
        "为您找到航班 CA8261，07:50 起飞，09:55 到达，票价 400 元。",
        [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)],
    )
    assert "CA8261" not in out
    assert "没有查到" in out


def test_fabricated_train_when_empty_is_corrected():
    out = _sanitize_fabricated_trip(
        "G71 次 08:00 发车，10:30 到达，二等座 553 元。",
        [_step("query_trains")], [_out("query_trains", TRAINS_EMPTY)],
    )
    assert "G71" not in out
    assert "没有查到" in out


def test_fabricated_flight_keeps_booking_link():
    out = _sanitize_fabricated_trip(
        "为您找到 MU5102，08:30 起飞。链接：https://flights.ctrip.com/x",
        [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)],
    )
    assert "MU5102" not in out
    assert "flights.ctrip.com" in out   # 链接保留


# ── 不应被改写（误伤防线）──────────────────────────────────────────────

def test_real_data_with_real_flight_number_kept():
    text = "为您找到 GJ8129，07:40 起飞，17:20 到达，票价 200 元。这是携程链接。"
    out = _sanitize_fabricated_trip(
        text, [_step("query_flights")], [_out("query_flights", FLIGHTS_REAL)])
    assert out == text
    assert "GJ8129" in out


def test_empty_result_only_link_is_kept():
    text = ("没查到航班，这是携程链接："
            "https://flights.ctrip.com/online/list/CA8261?dep=07:50。")
    out = _sanitize_fabricated_trip(
        text, [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)])
    assert out == text   # URL 已剥离，不触发
    assert "携程链接" in out


def test_empty_result_honest_reply_kept():
    text = "抱歉，没有查询到航班信息。您可以前往携程官网查看。"
    out = _sanitize_fabricated_trip(
        text, [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)])
    assert out == text


def test_flight_number_without_time_not_triggered():
    """用户追问/回声某航班号但无时刻，不视为编造。"""
    text = "CA8261 这趟航班这次没查到，可能日期不对。"
    out = _sanitize_fabricated_trip(
        text, [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)])
    assert out == text
    assert "CA8261" in out


def test_train_details_without_any_this_turn_query_are_blocked():
    history_echo = (
        "好的，您需要查询的是明天早上从武汉到贵阳的火车票，是吗？请稍等。\n"
        "1. 火车：D3552\n发车时间：06:48\n到达时间：14:48\n票价：248元。"
    )
    out = _sanitize_unsourced_train_reply(
        "我想点明天早上看到贵阳的火车票", history_echo, [], [],
    )
    assert "D3552" not in out and "06:48" not in out and "248" not in out
    assert "没有查到实时车次" in out


def test_train_followup_with_real_this_turn_data_is_kept():
    text = "D3552次06:48发车，这是本轮实时结果。"
    out = _sanitize_unsourced_train_reply(
        "明天武汉到贵阳的火车票", text,
        [_step("query_trains")],
        [_out("query_trains", {"days": [{"trains": [{
            "train_no": "D3552", "depart_time": "06:48",
        }]}]})],
    )
    assert out == text


def test_no_booking_tool_in_steps_not_triggered():
    text = "CA8261 07:50 起飞，是个不错的航班。"
    out = _sanitize_fabricated_trip(
        text, [_step("search_poi")], [_out("search_poi", {"pois": []})])
    assert out == text


def test_empty_reply_is_safe():
    assert _sanitize_fabricated_trip(
        "", [_step("query_flights")], [_out("query_flights", FLIGHTS_EMPTY)]) == ""


def test_train_recommendations_are_not_called_total_count():
    data = {
        **TRAINS_EMPTY,
        "total_count": 59,
        "available_count": 59,
        "returned_count": 3,
    }
    reply = "2026年12月13日武汉到北京的火车有3趟，分别是：Z88次、D36次。"
    out = _sanitize_trip_result_counts(
        reply, [_step("query_trains")], [_out("query_trains", data)]
    )
    assert "共匹配59趟" in out
    assert "可订59趟" in out
    assert "优先推荐的3条" in out
    assert "还有更多" in out
    assert "火车优先推荐3条" in out


def test_flight_recommendations_are_not_called_total_count():
    data = {"flights": FLIGHTS_REAL["flights"], "total_count": 12, "returned_count": 2}
    reply = "为您找到2个航班，CA8261 和 GJ8129。"
    out = _sanitize_trip_result_counts(
        reply, [_step("query_flights")], [_out("query_flights", data)]
    )
    assert "共匹配12个" in out
    assert "优先推荐的2条" in out
    assert "找到2个航班" not in out


def test_explicit_recommendation_reply_is_unchanged():
    data = {"total_count": 59, "available_count": 31, "returned_count": 3}
    reply = "本次共匹配59趟，以下仅优先推荐3条，还有更多可以继续查询。"
    assert _sanitize_trip_result_counts(
        reply, [_step("query_trains")], [_out("query_trains", data)]
    ) == reply


def test_equal_total_and_returned_does_not_add_more_notice():
    data = {"total_count": 2, "returned_count": 2}
    reply = "为您找到2个航班。"
    assert _sanitize_trip_result_counts(
        reply, [_step("query_flights")], [_out("query_flights", data)]
    ) == reply


def test_empty_markdown_link_is_removed_but_label_kept():
    reply = "可点击查看：[携程链接]()\n[真实链接](https://example.com)"
    out = _strip_empty_markdown_links(reply)
    assert "携程链接" in out
    assert "[携程链接]()" not in out
    assert "[真实链接](https://example.com)" in out

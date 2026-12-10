"""预订完成态误导护栏测试。

背景：本系统只有「查询 + 跳转官方购票页面」能力，没有任何下单/出票/支付工具。
但廉价模型在用户说「我要第一个 / 帮我订」后，可能幻觉出「已成功预订」——
这对视障用户尤其危险（会误以为票已订好）。

_sanitize_booking_claim 是最后一道确定性防线。本测试覆盖：
- 漏判：虚假完成态措辞（已预订/已出票/帮你订好）必须被纠正
- 误伤：正确引导句（打开页面/链接）、否定表述（还没订成）、非订票上下文
  （日程创建等）必须原样保留
- 信息保留：纠正后航班号/时间/价格等有用信息不丢失
"""
from agent.agent import _sanitize_booking_claim


def _flight_steps():
    return [{"tool": "query_flights", "ok": True, "args": {}}]


def _train_steps():
    return [{"tool": "query_trains", "ok": True, "args": {}}]


# ── 应被纠正（漏判防线）──────────────────────────────────────────────

def test_false_booking_flight_claim_is_corrected():
    out = _sanitize_booking_claim(
        "已成功预订武汉到成都的航班GJ8129。07:40武汉出发17:20到成都，票价200元。",
        _flight_steps(),
    )
    assert "已成功预订" not in out
    assert "还没有替你预订" in out
    # 有用信息应保留
    assert "GJ8129" in out
    assert "07:40" in out


def test_false_booking_train_ticket_issued_claim():
    out = _sanitize_booking_claim(
        "G71次已出票成功，二等座553元。请凭身份证进站。",
        _train_steps(),
    )
    assert "已出票成功" not in out
    assert "出票成功" not in out
    assert "还没有替你预订" in out


def test_false_booking_booked_for_you_claim():
    out = _sanitize_booking_claim(
        "我已经帮你订好第一个航班了，GJ8129。",
        _flight_steps(),
    )
    assert "帮你订好" not in out
    assert "还没有替你预订" in out


# ── 不应被改写（误伤防线）──────────────────────────────────────────────

def test_correct_guide_open_page_is_kept():
    text = ("已为你打开携程购票页面，请你本人登录并付款，我还没有代订。"
            "GJ8129 07:40起飞。")
    out = _sanitize_booking_claim(text, _flight_steps())
    assert out == text


def test_booking_link_guide_is_kept():
    text = "已把G71次的预订链接放在下方，点开后请你本人付款。"
    out = _sanitize_booking_claim(text, _train_steps())
    assert out == text


def test_negative_not_booked_yet_is_kept():
    text = "查询到了，但暂时还没有预订成功，需要你打开链接操作。"
    out = _sanitize_booking_claim(text, _flight_steps())
    assert out == text
    assert "还没有预订成功" in out


def test_plain_info_no_change():
    text = "GJ8129 07:40武汉起飞17:20到成都，经济舱参考价200元。"
    assert _sanitize_booking_claim(text, _flight_steps()) == text


# ── 上下文隔离：非订票场景绝不触发 ────────────────────────────────────

def test_schedule_creation_not_touched_without_booking_steps():
    text = "已成功为你创建明天下午3点的会议提醒。"
    steps = [{"tool": "search_poi", "ok": True, "args": {}}]
    assert _sanitize_booking_claim(text, steps) == text


def test_false_claim_without_booking_steps_not_triggered():
    # 即便文字虚假，只要本轮没查过票（没有 deeplink 上下文），不触发——
    # 避免在无关对话中把模型的自由发挥误删。
    text = "已成功预订武汉到成都的航班。"
    assert _sanitize_booking_claim(text, []) == text


def test_empty_reply_is_safe():
    assert _sanitize_booking_claim("", _flight_steps()) == ""

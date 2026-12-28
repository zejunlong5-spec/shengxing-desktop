# -*- coding: utf-8 -*-
"""日落提醒纯函数测试（不联网）。

背景：给实时天气加"天黑提醒"——视障/老年用户最怕天色暗下来后路况看不清。
规则：只在日落后 0 分钟、日落前 180 分钟内提醒；窗口外静默。
"""
from datetime import datetime

from agenda.weather import dark_hint

SUNSET = "2026-12-29T17:32"


def test_over_one_hour_says_hours_and_minutes():
    assert dark_hint(SUNSET, datetime(2026, 12, 29, 16, 0)) == \
        "距离天黑约 1 小时 32 分，早点回家"


def test_under_one_hour_says_minutes():
    assert dark_hint(SUNSET, datetime(2026, 12, 29, 17, 10)) == \
        "约 22 分钟后天黑，路上注意光线"


def test_outside_window_is_silent():
    """中午、以及天黑之后都不该提醒（避免凌晨/白天说废话）。"""
    assert dark_hint(SUNSET, datetime(2026, 12, 29, 12, 0)) == ""
    assert dark_hint(SUNSET, datetime(2026, 12, 29, 18, 0)) == ""


def test_boundary_exactly_at_sunset_is_silent():
    """正好日落时刻不提醒（left==0 不在窗口内）。"""
    assert dark_hint(SUNSET, datetime(2026, 12, 29, 17, 32)) == ""


def test_bad_input_never_raises():
    """空值/非法格式都必须静默返回空串，不能打断天气主流程。"""
    assert dark_hint("", None) == ""
    assert dark_hint(None, None) == ""
    assert dark_hint("不是时间", None) == ""
    assert dark_hint("2026-12-29", None) == ""

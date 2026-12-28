# -*- coding: utf-8 -*-
"""空气质量分级与推荐的纯函数测试（不联网）。

背景：给实时天气加空气质量播报（Open-Meteo CAMS，免 key）。
分档必须单调、无空洞、异常输入不抛错，否则播报会出现"未知"或跳档。
"""
from agenda.weather import aqi_category


def test_bands_boundaries_monotonic():
    """边界值必须落在预期档位，且随 aqi 增大等级不降。"""
    assert aqi_category(0)[0] == "优"
    assert aqi_category(20)[0] == "优"
    assert aqi_category(21)[0] == "良"
    assert aqi_category(40)[0] == "良"
    assert aqi_category(41)[0] == "轻度污染"
    assert aqi_category(80)[0] == "中度污染"
    assert aqi_category(100)[0] == "重度污染"
    assert aqi_category(101)[0] == "严重污染"


def test_hint_only_when_polluted():
    """优/良不给建议（别啰嗦），污染才给。"""
    assert aqi_category(10)[1] == ""
    assert aqi_category(30)[1] == ""
    for aqi in (50, 70, 90, 200):
        assert aqi_category(aqi)[1], f"AQI {aqi} 应该有建议"


def test_invalid_input_never_raises():
    """None / 字符串 / 负数都不能抛错——天气主流程不依赖它。"""
    assert aqi_category(None) == ("未知", "")
    assert aqi_category("abc")[0] == "未知"
    assert aqi_category(-1)[0] == "优"


def test_very_large_aqi_hits_last_band():
    """超大值落到最后一档，而不是空元组。"""
    name, hint = aqi_category(99999)
    assert name == "严重污染" and hint

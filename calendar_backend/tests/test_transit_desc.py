# -*- coding: utf-8 -*-
"""公交换乘方案口语化测试（不联网）。

背景：新增 query_bus_route 工具，让"怎么坐公交去某地"能直接念出来。
播报必须说清：多久、走多远、多少钱、坐几路车、在哪上下车、几站。
"""
from agent.map_tools import describe_transit


def test_full_plan_reads_naturally():
    r = {
        "duration_min": 69, "cost": 5.0, "walk_m": 1279,
        "steps": [
            {"type": "walk", "distance_m": 437},
            {"type": "bus", "line": "轨道交通5号线", "from": "武汉站东广场",
             "to": "司门口黄鹤楼", "stops": 15},
        ],
    }
    text = describe_transit(r)
    assert "大约 69 分钟" in text
    assert "步行约 1279 米" in text
    assert "票价约 5 元" in text
    assert "轨道交通5号线" in text
    assert "武汉站东广场上车" in text
    assert "司门口黄鹤楼下车" in text
    assert "共15站" in text


def test_none_and_empty_safe():
    """None 与空 dict 都视为"没有方案"，返回空串而不是半句话。"""
    assert describe_transit(None) == ""
    assert describe_transit({}) == ""


def test_zero_cost_omitted():
    """票价 0（免费/数据缺失）时不该念出"票价约 0 元"。"""
    text = describe_transit({"duration_min": 20, "cost": 0, "walk_m": 300, "steps": []})
    assert "票价" not in text
    assert "大约 20 分钟" in text


def test_multi_transfer_lists_all_lines():
    r = {
        "duration_min": 63, "cost": 6.0, "walk_m": 1181,
        "steps": [
            {"type": "bus", "line": "轨道交通4号线", "from": "武汉火车站",
             "to": "中南路", "stops": 11},
            {"type": "walk", "distance_m": 62},
            {"type": "bus", "line": "轨道交通2号线", "from": "中南路",
             "to": "杨家湾", "stops": 4},
        ],
    }
    text = describe_transit(r)
    assert text.count("乘轨道") == 2
    assert "中南路上车" in text and "中南路下车" in text


def test_rail_segment_supported():
    """城际/铁路段落也要能念出来。"""
    text = describe_transit({"steps": [{"type": "rail", "name": "武黄城际"}]})
    assert "武黄城际" in text

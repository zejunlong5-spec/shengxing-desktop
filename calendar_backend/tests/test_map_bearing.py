"""POI 距离与地理方位口语化（2026-12-29 新增）

桌面端没有指南针，只能给地理方位（"东北方向"），不能假装"正前方"。
"""

from agent.map_tools import bearing_word, distance_text


def test_bearing_eight_directions():
    assert bearing_word(30.0, 114.0, 30.0, 114.1) == "正东"
    assert bearing_word(30.0, 114.0, 30.0, 113.9) == "正西"
    assert bearing_word(30.0, 114.0, 30.1, 114.0) == "正北"
    assert bearing_word(30.0, 114.0, 29.9, 114.0) == "正南"
    assert bearing_word(30.0, 114.0, 30.1, 114.1) == "东北"
    assert bearing_word(30.0, 114.0, 29.9, 114.1) == "东南"
    assert bearing_word(30.0, 114.0, 30.1, 113.9) == "西北"
    assert bearing_word(30.0, 114.0, 29.9, 113.9) == "西南"


def test_bearing_same_point_is_safe():
    # 同一点：atan2(0,0)=0 → 正北，不抛异常即可
    assert isinstance(bearing_word(30.0, 114.0, 30.0, 114.0), str)


def test_distance_text_meters():
    assert distance_text("850") == "约 850 米"
    assert distance_text("32米") == "约 32 米"
    assert distance_text(120) == "约 120 米"


def test_distance_text_km():
    assert distance_text(1450) == "约 1.4 公里"
    assert distance_text("2200") == "约 2.2 公里"


def test_distance_text_empty_and_bad():
    assert distance_text(None) == ""
    assert distance_text("") == ""
    assert distance_text("很远") == ""

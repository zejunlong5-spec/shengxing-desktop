"""穿衣建议：把温度翻译成明确指令。

视障用户看不见天色、也感受不到室外温度，需要的是"穿羽绒服、戴帽子"这种指令，
而不是"最低 4 度"这种需要自己换算的数字。
"""
from agenda.weather import clothing_hint


def test_freezing_adds_hat_and_gloves():
    s = clothing_hint(-5)
    assert "羽绒服" in s and "帽子" in s and "手套" in s


def test_cold_band():
    assert "羽绒服或厚棉衣" in clothing_hint(5)


def test_mild_band():
    assert "厚外套加长袖" in clothing_hint(12)


def test_comfortable_band():
    assert "薄外套" in clothing_hint(20)


def test_warm_band():
    assert "薄长袖" in clothing_hint(25)


def test_hot_band_warns_heat():
    assert "防暑" in clothing_hint(33)


def test_rain_adds_umbrella():
    assert "带伞" in clothing_hint(10, 70)


def test_rain_at_freezing_warns_ice():
    s = clothing_hint(1, 80)
    assert "带伞" in s and "结冰" in s


def test_dry_no_umbrella():
    s = clothing_hint(10, 10)
    assert "带伞" not in s


def test_bad_input_returns_empty():
    assert clothing_hint(None) == ""
    assert clothing_hint("abc") == ""
    assert clothing_hint(None, "abc") == ""


def test_precip_string_tolerated():
    s = clothing_hint(8, "60")
    assert "带伞" in s

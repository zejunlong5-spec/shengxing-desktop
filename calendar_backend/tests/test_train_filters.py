"""I-5 —— 火车泛称与车型/时段筛选回归。"""
from __future__ import annotations

import pytest

from agenda.train_query import _train_matches_filters


TRAINS = [
    {"train_no": "G71", "depart_time": "08:10"},
    {"train_no": "C5601", "depart_time": "09:20"},
    {"train_no": "D2281", "depart_time": "10:30"},
    {"train_no": "K123", "depart_time": "14:00"},
    {"train_no": "Z456", "depart_time": "19:10"},
]


def _numbers(train_type="", departure_time=""):
    return [t["train_no"] for t in TRAINS
            if _train_matches_filters(t, train_type, departure_time)]


def test_generic_train_keeps_g_c_d_k():
    for generic in ("火车", "火车票", "列车", "车次", ""):
        assert set(_numbers(generic)) == {"G71", "C5601", "D2281", "K123", "Z456"}


@pytest.mark.parametrize("kind,prefixes", [
    ("高铁", ("G71", "C5601")),
    ("高速动车", ("G71", "C5601")),
    ("动车", ("D2281",)),
    ("普速", ("K123", "Z456")),
    ("卧铺", ("K123", "Z456")),
    ("直达", ("K123", "Z456")),
    ("特快", ("K123", "Z456")),
    ("K", ("K123", "Z456")),
])
def test_specific_train_type_filters(kind, prefixes):
    assert set(_numbers(kind)) == set(prefixes)


def test_departure_period_still_combines_with_train_type():
    assert _numbers("高铁", "上午") == ["G71", "C5601"]
    assert _numbers("火车", "下午") == ["K123"]
    assert _numbers("动车", "下午") == []
    assert _numbers("普速", "晚上") == ["Z456"]


def test_unknown_type_does_not_drop_trains_but_period_still_applies():
    assert set(_numbers("磁悬浮")) == {t["train_no"] for t in TRAINS}
    assert _numbers("磁悬浮", "晚上") == ["Z456"]

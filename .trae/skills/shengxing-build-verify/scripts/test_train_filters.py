"""火车车型/出发时段过滤：防止“晚上出发”仍播报早班车。"""
from agenda.train_query import _train_matches_filters


def test_train_type_filters():
    g = {"train_no": "G2", "depart_time": "09:00"}
    d = {"train_no": "D123", "depart_time": "10:00"}
    k = {"train_no": "K456", "depart_time": "20:00"}
    assert _train_matches_filters(g, "高铁", "")
    assert _train_matches_filters(d, "动车", "")
    assert not _train_matches_filters(d, "高铁", "")

    # “火车/列车/车次”是泛称，不能误删 G/C/D。
    for train in (g, d, k):
        for kind in ("火车", "列车", "车次"):
            assert _train_matches_filters(train, kind, ""), (train, kind)

    # 只有明确普速语义才排除 G/C/D。
    for kind in ("普速", "卧铺", "直达", "特快", "K/T/Z"):
        assert not _train_matches_filters(g, kind, ""), kind
        assert not _train_matches_filters(d, kind, ""), kind
        assert _train_matches_filters(k, kind, ""), kind


def test_departure_period_filters():
    morning = {"train_no": "G1", "depart_time": "06:31"}
    evening = {"train_no": "G17", "depart_time": "19:05"}
    night = {"train_no": "D9", "depart_time": "21:40"}
    assert not _train_matches_filters(morning, "", "晚上")
    assert _train_matches_filters(evening, "", "晚上")
    assert _train_matches_filters(night, "", "晚上")
    assert _train_matches_filters(morning, "", "早上")
    assert not _train_matches_filters(evening, "", "早上")

    # 泛称火车不按车型过滤，但时段条件仍必须生效。
    assert not _train_matches_filters(morning, "火车", "晚上")
    assert _train_matches_filters(evening, "火车", "晚上")
    assert _train_matches_filters(night, "火车", "晚上")


def test_unknown_period_does_not_drop_results():
    # 与“无法识别的过滤值不擅自排除车次”的约定一致。
    t = {"train_no": "G1", "depart_time": "09:00"}
    assert _train_matches_filters(t, "", "随便什么时候")


def test_missing_depart_time_excluded_when_period_requested():
    assert not _train_matches_filters({"train_no": "G1"}, "", "晚上")

"""12306 pipe 席别字段映射、失败语义与普速车次可订判断回归。"""

import json

from agenda import train_query as tq
from agenda.train_query import (
    _count_available,
    _fetch_day,
    _has_available_seat,
    _parse_train_from_pipe,
)


def _raw_train(number="Z88", overrides=None):
    parts = [""] * 40
    parts[3] = number
    parts[8] = "19:05"
    parts[9] = "07:19"
    parts[10] = "12:14"
    parts[16] = "BJP"
    parts[17] = "WHN"
    # This is seat_types, NOT 商务座余票.
    parts[35] = "1431"
    parts[23] = "--"
    parts[26] = "无"
    parts[28] = "有"
    parts[29] = "无"
    parts[30] = "--"
    parts[31] = "--"
    parts[32] = "--"
    for index, value in (overrides or {}).items():
        parts[index] = value
    return "|".join(parts)


def test_seat_types_is_not_parsed_as_business_class():
    train = _parse_train_from_pipe(_raw_train())
    assert train is not None
    assert train["seat_types"] == "1431"
    assert train["seats"]["商务座"] == "无此席别"
    assert train["seats"]["一等座"] == "无此席别"
    assert train["seats"]["二等座"] == "无此席别"
    assert train["seats"]["硬卧"] == "有"
    assert train["seats"]["硬座"] == "售罄"
    assert train["seats"]["无座"] == "售罄"
    assert _has_available_seat(train) is True
    assert _count_available(train) == 1


def test_gd_uses_current_standard_indices():
    train = _parse_train_from_pipe(_raw_train(
        number="G71",
        overrides={28: "--", 29: "--", 26: "有", 30: "12", 31: "无", 32: "3"},
    ))
    assert train["seats"]["二等座"] == "12张"
    assert train["seats"]["一等座"] == "售罄"
    assert train["seats"]["商务座"] == "3张"
    assert train["seats"]["无座"] == "有"
    assert _count_available(train) == 3


def test_all_sold_out_or_unavailable_is_not_bookable():
    train = _parse_train_from_pipe(_raw_train(overrides={
        23: "无", 26: "无", 28: "无", 29: "无",
        30: "无", 31: "无", 32: "无",
    }))
    assert _has_available_seat(train) is False
    assert _count_available(train) == 0


def test_waitlist_is_not_counted_as_available():
    train = _parse_train_from_pipe(_raw_train(overrides={28: "候补", 29: "候补"}))
    assert _has_available_seat(train) is False
    assert _count_available(train) == 0


class _FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


def _fake_urlopen(payloads):
    calls = []

    def open_url(req, timeout=10, context=None):
        calls.append(req.full_url)
        payload = payloads[min(len(calls) - 1, len(payloads) - 1)]
        if isinstance(payload, Exception):
            raise payload
        return _FakeResponse(payload)

    return open_url, calls


def test_http_200_business_failure_is_query_error_not_no_trains(monkeypatch):
    monkeypatch.setattr(tq, "_get_cookie", lambda: "cookie=test")
    monkeypatch.setattr(tq, "_12306_QUERY_URL", "https://example.invalid/query")
    monkeypatch.setattr(tq, "_12306_FALLBACK_URLS", ["https://example.invalid/fallback"])
    open_url, _ = _fake_urlopen([
        {"status": False, "messages": ["限流"]},
        {"status": False, "messages": ["系统繁忙"]},
    ])
    monkeypatch.setattr("urllib.request.urlopen", open_url)

    trains, reason = _fetch_day("WHN", "BJP", "2026-12-13")
    assert trains is None
    assert reason == "network"


def test_successful_empty_result_is_confirmed_no_trains(monkeypatch):
    monkeypatch.setattr(tq, "_get_cookie", lambda: "cookie=test")
    monkeypatch.setattr(tq, "_12306_QUERY_URL", "https://example.invalid/query")
    monkeypatch.setattr(tq, "_12306_FALLBACK_URLS", [])
    open_url, _ = _fake_urlopen([{"status": True, "data": {"result": []}}])
    monkeypatch.setattr("urllib.request.urlopen", open_url)

    trains, reason = _fetch_day("WHN", "BJP", "2026-12-13")
    assert trains is None
    assert reason == "no_trains"


def _v105_raw(from_code="BXP", from_no="01"):
    return _raw_train(
        number="V105",
        overrides={
            2: "240000V10500", 4: "BXP", 5: "BJQ",
            6: from_code, 7: "GZG", 8: "23:31" if from_no == "01" else "23:53",
            9: "20:41", 10: "21:10" if from_no == "01" else "20:48",
            16: from_no, 17: "13", 28: "14", 29: "无",
        },
    )


def _mock_vap_gzg_query(monkeypatch, from_is_city):
    def resolve(value):
        if value in ("VAP", "北京北"):
            return {"status": "station", "selected": {"station_name": "北京北", "station_code": "VAP", "city": "北京"}}
        if value in ("北京", "BJP"):
            return {"status": "city", "selected": {"station_name": "北京", "station_code": "BJP", "city": "北京"}}
        if value in ("GZG", "赣州"):
            return {"status": "station", "selected": {"station_name": "赣州", "station_code": "GZG", "city": "赣州"}}
        raise AssertionError(value)

    monkeypatch.setattr(tq, "_resolve_train_input", resolve)
    monkeypatch.setattr(tq, "_warm_station_name_cache", lambda: None)
    monkeypatch.setattr(tq, "_station_name", lambda code: {
        "VAP": "北京北", "BJP": "北京", "BXP": "北京西", "FTP": "北京丰台", "GZG": "赣州",
    }.get(code, code))
    monkeypatch.setattr(tq, "_get_cookie", lambda: "cookie=test")
    monkeypatch.setattr(tq, "_12306_QUERY_URL", "https://example.invalid/query")
    monkeypatch.setattr(tq, "_12306_FALLBACK_URLS", [])
    payload = {"status": True, "data": {
        "result": [_v105_raw("BXP", "01"), _v105_raw("FTP", "02")],
        "map": {"BXP": "北京西", "FTP": "北京丰台", "GZG": "赣州"},
    }}
    open_url, calls = _fake_urlopen([payload])
    monkeypatch.setattr("urllib.request.urlopen", open_url)
    return calls


def test_specific_station_filters_same_city_trains_and_uses_actual_route(monkeypatch):
    _mock_vap_gzg_query(monkeypatch, from_is_city=False)
    result = tq.query_trains("VAP", "GZG", "2026-12-14", "2026-12-14", events=[])
    day = result["days"][0]
    assert day["total_count"] == 0
    assert day["trains"] == []
    assert day["from_station_filtered_count"] == 2


def test_city_query_keeps_same_city_trains_with_actual_station_and_next_day(monkeypatch):
    _mock_vap_gzg_query(monkeypatch, from_is_city=True)
    result = tq.query_trains("北京", "GZG", "2026-12-14", "2026-12-14", events=[])
    day = result["days"][0]
    assert day["total_count"] == 2
    assert day["from_station_filtered_count"] == 0
    trains = {t["from_code"]: t for t in day["trains"]}
    assert set(trains) == {"BXP", "FTP"}
    assert trains["BXP"]["from_station"] == "北京西"
    assert trains["FTP"]["from_station"] == "北京丰台"
    assert trains["BXP"]["arrive_day_offset"] == 1
    assert "fs=%E5%8C%97%E4%BA%AC%E8%A5%BF,BXP" in trains["BXP"]["deeplink"]
    assert "fs=%E5%8C%97%E4%BA%AC%E4%B8%B0%E5%8F%B0,FTP" in trains["FTP"]["deeplink"]
    assert "ts=%E8%B5%A3%E5%B7%9E,GZG" in trains["BXP"]["deeplink"]


def test_missing_result_list_is_query_error(monkeypatch):
    monkeypatch.setattr(tq, "_get_cookie", lambda: "cookie=test")
    monkeypatch.setattr(tq, "_12306_QUERY_URL", "https://example.invalid/query")
    monkeypatch.setattr(tq, "_12306_FALLBACK_URLS", [])
    open_url, _ = _fake_urlopen([{"status": True, "data": {}}])
    monkeypatch.setattr("urllib.request.urlopen", open_url)

    trains, reason = _fetch_day("WHN", "BJP", "2026-12-13")
    assert trains is None
    assert reason == "network"

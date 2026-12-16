"""全国车站/机场通用解析与自然语言录入回归。"""
import json

import pytest

from crud import (
    _station_candidates,
    get_stations,
    resolve_station_query,
)
from db import get_db
from intent import extract_trip_params


@pytest.fixture
def station_rows():
    rows = [
        ("武汉", "武汉", "WHN", "train"),
        ("武汉", "武汉东", "LFN", "train"),
        ("武汉", "汉口", "HKN", "train"),
        ("库车", "库车", "KCR", "train"),
        ("莎车", "莎车", "SCR", "train"),
        ("南京", "南京", "NJH", "train"),
        ("南京", "南京", "NJN", "train"),  # 模拟生产库“南京站”历史重复名
        ("成都", "天府机场", "TIE", "train"),
        ("武汉", "武汉天河国际机场", "WUH", "airport"),
        ("成都", "成都双流国际机场", "CTU", "airport"),
        ("成都", "成都天府国际机场", "TFU", "airport"),
        ("东河", "东天河机场", "XXX", "airport"),
        ("西河", "西天河机场", "YYY", "airport"),
    ]
    with get_db() as conn:
        conn.execute("DELETE FROM stations WHERE station_code IN ('WHN','LFN','HKN','KCR','SCR','NJH','NJN','TIE','WUH','CTU','TFU','XXX','YYY','TYO')")
        conn.executemany(
            "INSERT INTO stations(city,station_name,station_code,station_type,country,priority) "
            "VALUES (?,?,?,?,'中国',10)",
            rows,
        )
        # 南京 NJN 的标准名称在真实快照中是“南京站”，这里单独修正。
        conn.execute("UPDATE stations SET station_name='南京站' WHERE station_code='NJN'")
    import intent
    intent._KNOWN_PLACES_CACHE = None
    yield
    with get_db() as conn:
        conn.execute("DELETE FROM stations WHERE station_code IN ('WHN','LFN','HKN','KCR','SCR','NJH','NJN','TIE','WUH','CTU','TFU','XXX','YYY')")
    intent._KNOWN_PLACES_CACHE = None


def test_non_major_city_station_extracted_from_text(station_rows):
    result = extract_trip_params("明天从武汉东到汉口的高铁", date_str="2026-12-12")
    assert result["from_station"] == "武汉东"
    assert result["to_station"] == "汉口"
    assert result["from_city"] == "武汉"


def test_nanjing_station_not_collapsed_to_city_station(station_rows):
    result = resolve_station_query("南京站", "train")
    assert result["status"] == "station"
    # NJN 是旧内置代码，统一归一到当前 12306 快照的 NJH。
    assert result["selected"]["station_code"] == "NJH"


def test_nanjing_station_survives_early_regex_extraction(station_rows):
    result = extract_trip_params("南京站到上海虹桥的高铁", date_str="2026-12-12")
    assert result["from_station"] == "南京"
    assert result["from_city"] == "南京"
    # 测试库没有上海虹桥时保留原文，不能提前被删成“上海”。
    assert result["to_station"] == "上海虹桥"


@pytest.mark.parametrize("query,code", [
    ("库车站", "KCR"), ("库车火车站", "KCR"),
    ("莎车站", "SCR"), ("莎车火车站", "SCR"),
    ("北京车站", None),
])
def test_station_suffix_does_not_cut_short_name(station_rows, query, code):
    result = resolve_station_query(query, "train")
    if code:
        assert result["selected"]["station_code"] == code
    else:
        # 测试库没有北京站，必须明确未找到，不能误解析成“北京”或任意站。
        assert result["status"] == "not_found"


def test_wuhan_east_not_replaced_by_wuhan(station_rows):
    result = resolve_station_query("武汉东站", "train")
    assert result["selected"]["station_code"] == "LFN"


def test_city_with_suffix_is_not_station_suffix(station_rows):
    result = resolve_station_query("武汉市", "airport")
    assert result["status"] == "city"
    assert {r["station_code"] for r in result["candidates"]} == {"WUH"}


def test_ambiguous_short_airport_name_returns_candidates(station_rows):
    result = resolve_station_query("天河机场", "airport")
    assert result["status"] == "ambiguous"
    assert {r["station_code"] for r in result["candidates"]} >= {"XXX", "YYY"}


def test_known_code_is_case_insensitive(station_rows):
    assert resolve_station_query("wuh", "airport")["selected"]["station_code"] == "WUH"
    assert resolve_station_query("lfn", "train")["selected"]["station_code"] == "LFN"


def test_train_query_uses_code_instead_of_city_default(station_rows):
    from agenda.train_query import _resolve_train_input
    result = _resolve_train_input("NJH")
    assert result["status"] == "station"
    assert result["selected"]["station_name"] == "南京"
    assert result["selected"]["station_code"] == "NJH"


def test_airport_without_iata_code_remains_selectable(station_rows):
    from crud import get_cities, get_countries
    with get_db() as conn:
        conn.execute(
            "INSERT INTO stations(city,station_name,station_code,station_type,country,priority) "
            "VALUES ('Chofu','Chofu Airport','RJTF','airport','日本',0)"
        )
    try:
        cities = {c["name"] for c in get_cities("airport")}
        countries = {c["name"] for c in get_countries("airport")}
        assert "Chofu" in cities
        assert "日本" in countries
        result = resolve_station_query("Chofu Airport", "airport")
        assert result["selected"]["station_code"] == "RJTF"
    finally:
        with get_db() as conn:
            conn.execute("DELETE FROM stations WHERE station_code='RJTF'")


def test_all_snapshot_train_names_and_codes_resolve():
    """遍历内置 12306 快照，防止只支持热门城市或少数示例。"""
    with open("stations_snapshot.json", encoding="utf-8") as f:
        snapshot = json.load(f)
    rows = [
        {"city": city, "station_name": name, "station_code": code}
        for city, name, code, _priority in snapshot
    ]
    failures = []
    for row in rows:
        by_name = _station_candidates(rows, row["station_name"], "train")
        if row["station_code"] not in {r["station_code"] for r in by_name}:
            failures.append(("name", row["station_name"], row["station_code"]))
        by_code = _station_candidates(rows, row["station_code"], "train")
        if not any(r["station_code"] == row["station_code"] for r in by_code):
            failures.append(("code", row["station_name"], row["station_code"]))
    assert not failures[:20]


def test_all_snapshot_caac_airport_names_and_codes_resolve():
    with open("airports_snapshot.json", encoding="utf-8") as f:
        snapshot = json.load(f)
    rows = [
        {"city": city, "station_name": name, "station_code": code}
        for city, name, code, _priority in snapshot
    ]
    failures = []
    for row in rows:
        by_name = _station_candidates(rows, row["station_name"], "airport")
        if row["station_code"] not in {r["station_code"] for r in by_name}:
            failures.append(("name", row["station_name"], row["station_code"]))
        by_code = _station_candidates(rows, row["station_code"], "airport")
        if not any(r["station_code"] == row["station_code"] for r in by_code):
            failures.append(("code", row["station_name"], row["station_code"]))
    assert not failures[:20]

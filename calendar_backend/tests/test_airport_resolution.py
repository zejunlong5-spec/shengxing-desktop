"""机场名称解析回归：城市名、机场全名/简称与 IATA 码不能混用。"""
import json
from datetime import date, timedelta

import pytest

from agent.tools import _query_flights
from crud import get_stations_by_city
from db import get_db


_ROWS = [
    ("武汉", "武汉天河国际机场", "WUH", 90),
    ("成都", "成都双流国际机场", "CTU", 80),
    ("成都", "成都天府国际机场", "TFU", 90),
]


@pytest.fixture
def airport_rows():
    with get_db() as conn:
        conn.execute(
            "DELETE FROM stations WHERE station_type='airport' AND station_code IN ('WUH','CTU','TFU')"
        )
        conn.executemany(
            "INSERT INTO stations(city, station_name, station_code, station_type, priority, country) "
            "VALUES (?, ?, ?, 'airport', ?, '中国')",
            _ROWS,
        )
    yield
    with get_db() as conn:
        conn.execute(
            "DELETE FROM stations WHERE station_type='airport' AND station_code IN ('WUH','CTU','TFU')"
        )


def _codes(rows):
    return {r["station_code"] for r in rows}


def test_full_wuhan_tianhe_name_resolves_wuh(airport_rows):
    rows = get_stations_by_city("武汉天河机场", station_type="airport")
    assert _codes(rows) == {"WUH"}


def test_airport_code_resolves_exact_airport(airport_rows):
    rows = get_stations_by_city("tfu", station_type="airport")
    assert _codes(rows) == {"TFU"}


def test_city_name_still_returns_all_city_airports(airport_rows):
    rows = get_stations_by_city("成都", station_type="airport")
    assert _codes(rows) == {"CTU", "TFU"}


def test_full_tianfu_name_does_not_fall_back_to_shuangliu(airport_rows):
    rows = get_stations_by_city("成都天府机场", station_type="airport")
    assert _codes(rows) == {"TFU"}


def test_query_flights_without_date_asks_instead_of_defaulting_tomorrow(monkeypatch):
    def fail_resolution(*args, **kwargs):
        raise AssertionError("missing date must be rejected before airport/network query")

    monkeypatch.setattr("routes.flights._resolve_flight_endpoints", fail_resolution)
    result = json.loads(_query_flights({"from_city": "武汉", "to_city": "成都"}))
    assert result["ok"] is False
    assert "缺少出发日期" in result["msg"]


def test_query_flights_passes_resolved_airport_codes(airport_rows, monkeypatch):
    import routes.flights as flights_routes

    travel_date = (date.today() + timedelta(days=1)).isoformat()
    captured = {}

    def fake_search_flights(*, from_code, to_code, date):
        captured.update({"from": from_code, "to": to_code, "date": date})
        return {
            "data": {
                "configured": True,
                "flights": [],
                "ctrip_url": "https://flights.ctrip.com/example",
            }
        }

    monkeypatch.setattr(flights_routes, "search_flights", fake_search_flights)
    result = json.loads(_query_flights({
        "from_city": "武汉天河机场",
        "to_city": "成都天府机场",
        "date": travel_date,
    }))

    assert result["ok"] is True
    assert result["data"]["from_code"] == "WUH"
    assert result["data"]["to_code"] == "TFU"
    assert captured == {"from": "WUH", "to": "TFU", "date": travel_date}


def test_explicit_flight_parser_locks_tianhe_and_tianfu(airport_rows):
    from agent.agent import _explicit_flight_query
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    args = _explicit_flight_query("我想订明天早上武汉天河机场到成都天府机场的机票")
    assert args == {
        "from_city": "武汉天河机场", "to_city": "成都天府机场", "date": tomorrow,
    }
    assert _explicit_flight_query("明天武汉到昆明的火车票") is None


def test_flight_morning_filter_excludes_afternoon(airport_rows, monkeypatch):
    import routes.flights as flights_routes
    travel_date = (date.today() + timedelta(days=1)).isoformat()

    monkeypatch.setattr(flights_routes, "search_flights", lambda **kwargs: {"data": {
        "flights": [
            {"flightno": "MU1", "depart_time": "08:00", "arrive_time": "10:00"},
            {"flightno": "MU2", "depart_time": "15:00", "arrive_time": "17:00"},
        ], "count": 2, "query_status": "ok",
        "ctrip_url": "https://flights.ctrip.com/test",
    }})
    result = json.loads(_query_flights({
        "from_city": "武汉天河机场", "to_city": "成都天府机场",
        "date": travel_date, "departure_time": "上午",
    }))
    assert result["ok"] is True
    data = result["data"]
    assert [f["flightno"] for f in data["flights"]] == ["MU1"]
    assert data["total_count"] == 1 and data["all_day_total"] == 2


def test_city_query_merges_all_airports_and_dedupes(airport_rows, monkeypatch):
    import routes.flights as flights_routes

    calls = []

    def fake_route(from_code, to_code, dep_date):
        calls.append((from_code, to_code))
        if from_code == "CTU":
            raise RuntimeError("temporary airport outage")
        return [{
            "flightno": "EU1234",
            "from_code": from_code,
            "to_code": to_code,
            "depart_time": "10:00",
            "arrive_time": "12:00",
            "price": "500",
        }]

    monkeypatch.setattr(flights_routes.fliggy_client, "search_flights", fake_route)
    resp = flights_routes.search_flights_route(from_code="成都", to_code="武汉", date="2026-12-12")
    data = resp["data"]

    # Wuhan is inserted by this fixture too; use a direct destination code so
    # only Chengdu's two origins are under test.
    assert set(calls) == {("CTU", "WUH"), ("TFU", "WUH")}
    assert data["from_airports"] == ["CTU", "TFU"]
    assert data["count"] == 1
    assert data["flights"][0]["flightno"] == "EU1234"
    assert len(data["partial_errors"]) == 1
    assert data["query_status"] == "partial_failure"


def test_all_city_routes_failed_is_not_zero_results(airport_rows, monkeypatch):
    import routes.flights as flights_routes

    def fail_route(from_code, to_code, dep_date):
        raise RuntimeError("provider outage")

    monkeypatch.setattr(flights_routes.fliggy_client, "search_flights", fail_route)
    from datetime import date as _date, timedelta as _timedelta
    future_date = (_date.today() + _timedelta(days=7)).isoformat()
    resp = flights_routes.search_flights_route(from_code="成都", to_code="武汉", date=future_date)
    data = resp["data"]
    assert data["count"] == 0
    assert data["query_status"] == "query_failed"
    assert len(data["partial_errors"]) == 2

    monkeypatch.setattr(flights_routes, "search_flights_route", lambda **kwargs: resp)
    agent_result = json.loads(_query_flights({
        "from_city": "成都", "to_city": "武汉", "date": future_date,
    }))
    assert agent_result["ok"] is False
    assert "未能确认" in agent_result["msg"]


def test_specific_airport_query_does_not_expand_to_city(airport_rows, monkeypatch):
    import routes.flights as flights_routes

    calls = []

    def fake_route(from_code, to_code, dep_date):
        calls.append((from_code, to_code))
        return []

    monkeypatch.setattr(flights_routes.fliggy_client, "search_flights", fake_route)
    flights_routes.search_flights_route(from_code="成都天府机场", to_code="WUH", date="2026-12-19")
    assert calls == [("TFU", "WUH")]


def test_trip_voice_airport_mode_uses_airport_codes(airport_rows):
    from routes.voice import _from_trip_result

    result = _from_trip_result({
        "trip": {
            "from_station": "武汉天河机场",
            "to_station": "成都天府机场",
            "date": "2026-12-12",
        },
        "method": "llm",
    }, raw_text="查明天武汉到成都天府的机票", mode="airport")

    assert result["mode"] == "airport"
    assert result["from_code"] == "WUH"
    assert result["to_code"] == "TFU"
    assert result["from_country"] == "中国"
    assert "航班" in result["speech"]


def test_main_voice_parse_detects_flight_context(airport_rows):
    from routes.voice import _from_parse_result

    result = _from_parse_result({
        "intent": "trip",
        "trip": {
            "from_station": "武汉天河机场",
            "to_station": "成都天府机场",
            "date": "2026-12-12",
        },
    }, raw_text="查一下武汉天河到成都天府的航班")

    params = result["params"]
    assert params["mode"] == "airport"
    assert params["from_code"] == "WUH"
    assert params["to_code"] == "TFU"


def test_unknown_flight_endpoint_returns_specific_400(airport_rows):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.flights import router as flights_router

    app = FastAPI()
    app.include_router(flights_router)
    client = TestClient(app)
    response = client.get("/api/flights/search", params={
        "from": "不存在的机场", "to": "TFU", "date": "2026-12-12",
    })

    assert response.status_code == 400
    body = response.json()
    assert body["detail"]["status"] == "error"
    assert "没找到出发地" in body["detail"]["message"]

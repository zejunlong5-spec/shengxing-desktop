import json
from datetime import date, timedelta

import pytest

from agent import tools


def test_resolve_weather_relative_dates_uses_real_today(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 14)

    monkeypatch.setattr(tools, "date_cls", FixedDate)
    assert tools._resolve_weather_date("")[0] == "2026-12-14"
    assert tools._resolve_weather_date("明天") == ("2026-12-15", 1)
    assert tools._resolve_weather_date("后天") == ("2026-12-16", 2)
    assert tools._resolve_weather_date("2026-12-20") == ("2026-12-20", 6)
    with pytest.raises(ValueError):
        tools._resolve_weather_date("2026-12-13")


def test_tomorrow_weather_selects_matching_daily_row(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 14)

    monkeypatch.setattr(tools, "date_cls", FixedDate)
    payload = {
        "current": {"time": "2026-12-14T07:00", "temperature_2m": 4,
                     "apparent_temperature": 2, "weather_code": 0},
        "daily": {
            "time": ["2026-12-14", "2026-12-15"],
            "weather_code": [0, 3],
            "temperature_2m_max": [9, 12],
            "temperature_2m_min": [1, 5],
            "precipitation_probability_max": [10, 70],
        },
    }
    requested_urls = []

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(payload).encode()

    def fake_urlopen(req, timeout):
        requested_urls.append(req.full_url)
        return FakeResponse()

    monkeypatch.setattr(tools.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(tools, "CITY_GEO", {}, raising=False)
    result = json.loads(tools._query_weather({"city": "武汉", "date": "明天"}))

    assert result["ok"] is True
    data = result["data"]
    assert data["target_date"] == "2026-12-15"
    assert data["is_forecast"] is True
    assert data["condition"] == "阴"
    assert data["high"] == 12 and data["low"] == 5
    assert data["precip_prob"] == 70
    assert "temperature" not in data
    assert "forecast_days=2" in requested_urls[0]
    assert "2026-12-15" in result["msg"]


def test_today_weather_keeps_realtime_fields(monkeypatch):
    payload = {
        "current": {"time": "2026-12-14T07:00", "temperature_2m": 4,
                     "apparent_temperature": 2, "weather_code": 0,
                     "relative_humidity_2m": 80, "wind_speed_10m": 3},
        "daily": {"time": ["2026-12-14"], "weather_code": [0],
                  "temperature_2m_max": [9], "temperature_2m_min": [1],
                  "precipitation_probability_max": [10]},
    }

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(payload).encode()

    monkeypatch.setattr(tools.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    result = json.loads(tools._query_weather({"city": "武汉", "date": "今天"}))
    data = result["data"]
    assert data["is_forecast"] is False
    assert data["temperature"] == 4 and data["feels_like"] == 2
    assert data["high"] == 9 and data["low"] == 1

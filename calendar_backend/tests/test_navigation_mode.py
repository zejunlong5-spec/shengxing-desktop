import json
from urllib.parse import parse_qs, urlparse

from agent.map_tools import navigation_url
from agent import tools


def test_navigation_url_maps_travel_modes():
    for mode, expected in [("car", "car"), ("walk", "walk"), ("bus", "bus"), ("ride", "ride")]:
        url = navigation_url(30.5, 114.3, "目的地", mode=mode)
        assert parse_qs(urlparse(url).query)["mode"] == [expected]
    assert "mode=car" in navigation_url(30.5, 114.3)
    assert "mode=car" in navigation_url(30.5, 114.3, mode="unknown")


def test_explicit_origin_overrides_ip_location_and_is_named_in_link(monkeypatch):
    def fake_geocode(name, city=""):
        if name == "武汉工程大学武昌校区南门":
            return {"lat": 30.52, "lon": 114.38, "name": name, "source": "amap"}
        if name == "江汉路步行街":
            return {"lat": 30.58, "lon": 114.29, "address": name, "source": "amap"}
        raise AssertionError(f"unexpected geocode: {name}")

    monkeypatch.setattr("agent.map_tools.geocode", fake_geocode)
    monkeypatch.setattr("agent.session_store.get_session_location", lambda sid: {
        "lat": 30.5013, "lon": 114.3905, "city": "武汉",
    })
    result = json.loads(tools._navigate_to({
        "destination": "江汉路步行街",
        "origin": "武汉工程大学武昌校区南门",
        "mode": "walk",
    }, "test-session"))

    assert result["ok"] is True
    data = result["data"]
    query = parse_qs(urlparse(data["nav_url"]).query)
    assert data["from_name"] == "武汉工程大学武昌校区南门"
    assert query["from"] == ["114.38,30.52,武汉工程大学武昌校区南门"]
    assert query["from_coordinate"] == ["gaode"]
    assert "114.3905,30.5013" not in data["nav_url"]


def test_unlisted_school_gate_falls_back_to_main_campus_not_ip(monkeypatch):
    calls = []

    def fake_geocode(name, city=""):
        calls.append(name)
        if name == "武汉工程大学":
            return {"lat": 30.5045, "lon": 114.3845, "name": "武汉工程大学", "source": "nominatim"}
        if name == "江汉路步行街":
            return {"lat": 30.58, "lon": 114.29, "source": "amap"}
        return None

    monkeypatch.setattr("agent.map_tools.geocode", fake_geocode)
    monkeypatch.setattr("agent.session_store.get_session_location", lambda sid: {
        "lat": 30.5013, "lon": 114.3905, "city": "武汉",
    })
    result = json.loads(tools._navigate_to({
        "destination": "江汉路步行街",
        "origin": "武汉工程大学武昌校区南门", "mode": "walk",
    }, "test-session"))

    assert result["ok"] is True
    data = result["data"]
    assert data["origin"] == "武汉工程大学武昌校区南门"
    assert data["origin_approximate"] is True
    assert data["from_name"].startswith("武汉工程大学（原说法：")
    query = parse_qs(urlparse(data["nav_url"]).query)
    assert query["from"] == ["114.3845,30.5045,武汉工程大学（原说法：武汉工程大学武昌校区南门）"]
    assert "武汉工程大学武昌校区南门" in calls


def test_set_location_uses_same_school_gate_fallback(monkeypatch):
    pinned = {}

    def fake_geocode(name, city=""):
        if name == "武汉工程大学":
            return {"lat": 30.5045, "lon": 114.3845, "address": "武汉工程大学"}
        return None

    monkeypatch.setattr("agent.map_tools.geocode", fake_geocode)
    monkeypatch.setattr("agent.map_tools.reverse_geocode", lambda lat, lon: "武汉工程大学")
    monkeypatch.setattr("agent.map_tools.get_city", lambda lat, lon: "武汉")
    monkeypatch.setattr("agent.session_store.get_session_location", lambda sid: None)
    monkeypatch.setattr("agent.session_store.pin_session_location", lambda sid, lat, lon, addr, city: pinned.update(
        sid=sid, lat=lat, lon=lon, address=addr, city=city,
    ))

    result = json.loads(tools._set_location({
        "address": "武汉工程大学武昌校区南门",
    }, "session-pin"))

    assert result["ok"] is True
    assert pinned["lat"] == 30.5045 and pinned["lon"] == 114.3845
    assert "已定位到" in pinned["address"] and "主体" in pinned["address"]


def test_explicit_origin_geocode_failure_does_not_silently_use_ip(monkeypatch):
    monkeypatch.setattr("agent.map_tools.geocode", lambda name, city="": None)
    monkeypatch.setattr("agent.session_store.get_session_location", lambda sid: {
        "lat": 30.5, "lon": 114.3, "city": "武汉",
    })
    result = json.loads(tools._navigate_to({
        "destination": "江汉路步行街", "origin": "不存在的起点", "mode": "walk",
    }, "test-session"))
    assert result["ok"] is False
    assert "起点" in result["msg"] and "不存在的起点" in result["msg"]


def test_navigation_origin_extraction_from_real_wording():
    from agent.agent import _explicit_navigation_origin

    text = "我现在武汉工程大学武昌校区南门，我打算去江汉路步行街，请问该怎么走"
    assert _explicit_navigation_origin(text) == "武汉工程大学武昌校区南门"
    assert _explicit_navigation_origin("从武汉站出发去江汉路怎么走") == "武汉站"
    assert _explicit_navigation_origin("我要去江汉路步行街怎么走") == ""
    assert _explicit_navigation_origin("导航去武汉站") == ""


def test_walking_navigation_does_not_claim_driving_route(monkeypatch):
    monkeypatch.setattr("agent.map_tools.geocode", lambda *a, **k: {
        "lat": 30.5, "lon": 114.3, "address": "测试目的地", "source": "nominatim",
    })
    monkeypatch.setattr("agent.session_store.get_session_location", lambda sid: {
        "lat": 30.4, "lon": 114.2, "city": "武汉",
    })

    def fail_driving_route(*args, **kwargs):
        raise AssertionError("walking must not calculate driving duration")

    monkeypatch.setattr("agent.map_tools.driving_route", fail_driving_route)
    result = json.loads(tools._navigate_to(
        {"destination": "武汉站", "mode": "步行"}, "test-session",
    ))
    assert result["ok"] is True
    data = result["data"]
    assert data["mode"] == "walk"
    assert data["distance_km"] is None and data["duration_min"] is None
    assert "mode=walk" in data["nav_url"]
    assert "步行导航" in result["msg"] and "开车" not in result["msg"]

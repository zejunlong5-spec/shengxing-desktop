"""开放数据航班兜底 flight_open（2026-12-29 新增）

飞常准欠费（HTTP 403 余额不足）后实时航班动态整条不可用，
本模块用 adsbdb（航线/呼号）+ adsb.lol（ADS-B 实时位置）免 key 兜底。

单测一律 monkeypatch 掉网络（_get_json），不发真实请求；
真实活性由 %TEMP% 下的实测脚本验证，不进 pytest。
"""

import json

import pytest

import flight_open as FO


@pytest.fixture(autouse=True)
def _clear_cache():
    FO.clear_cache()
    yield
    FO.clear_cache()


# ── 航班号归一化 ────────────────────────────────────────────────────────────
def test_normalize_flight_no_variants():
    assert FO.normalize_flight_no("mu5102") == "MU5102"
    assert FO.normalize_flight_no(" MU 5102 ") == "MU5102"
    assert FO.normalize_flight_no("MU-5102") == "MU5102"
    assert FO.normalize_flight_no("3U8888") == "3U8888"
    assert FO.normalize_flight_no("MF8106A") == "MF8106A"
    assert FO.normalize_flight_no("") == ""
    assert FO.normalize_flight_no("北京") == ""
    assert FO.normalize_flight_no("5102") == ""


# ── 航线（adsbdb）────────────────────────────────────────────────────────────
_ROUTE_PAYLOAD = {
    "response": {
        "flightroute": {
            "callsign": "MF8106",
            "callsign_icao": "CXA8106",
            "callsign_iata": "MF8106",
            "airline": {"name": "Xiamen Airlines", "icao": "CXA", "iata": "MF", "country": "China"},
            "origin": {
                "iata_code": "PKX", "icao_code": "ZBAD", "name": "Beijing Daxing International Airport",
                "municipality": "Beijing", "country_name": "China",
                "latitude": 39.50995, "longitude": 116.41092,
            },
            "destination": {
                "iata_code": "XMN", "icao_code": "ZSAM", "name": "Xiamen Gaoqi International Airport",
                "municipality": "Xiamen", "country_name": "China",
                "latitude": 24.544, "longitude": 118.128,
            },
        }
    }
}


def test_resolve_route_ok(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (_ROUTE_PAYLOAD, None))
    res = FO.resolve_route("mf8106")
    assert res["ok"] is True
    route = res["route"]
    assert route["callsign_icao"] == "CXA8106"
    assert route["airline_name"] == "Xiamen Airlines"
    assert route["origin"]["iata"] == "PKX"
    assert route["destination"]["city"] == "Xiamen"


def test_resolve_route_not_found(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (None, "not_found"))
    res = FO.resolve_route("ZZ9999")
    assert res["ok"] is False
    assert "没查到" in res["error"]


def test_resolve_route_network_error(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (None, "网络不通：timeout"))
    res = FO.resolve_route("MF8106")
    assert res["ok"] is False
    assert "航线查询失败" in res["error"]


def test_resolve_route_bad_format():
    res = FO.resolve_route("北京到上海")
    assert res["ok"] is False
    assert "航班号格式不对" in res["error"]


# ── 实时位置（adsb.lol）──────────────────────────────────────────────────────
_STATE_AIRBORNE = {
    "ac": [{
        "hex": "781f34", "flight": "CXA8106 ", "r": "B-32DP", "t": "A21N",
        "alt_baro": 31100, "gs": 483.8, "track": 171.92,
        "lat": 30.178559, "lon": 117.039716, "seen": 1.9, "baro_rate": 0,
    }],
    "msg": "No error", "total": 1,
}

_STATE_GROUND = {
    "ac": [{
        "hex": "781f34", "flight": "CXA8106 ", "r": "B-32DP", "t": "A21N",
        "alt_baro": "ground", "gs": 12.0, "track": 90.0,
        "lat": 24.544, "lon": 118.128, "seen": 0.5,
    }],
    "msg": "No error", "total": 1,
}


def test_live_state_airborne_units(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (_STATE_AIRBORNE, None))
    res = FO.live_state("CXA8106")
    assert res["ok"] is True
    st = res["state"]
    assert st["on_ground"] is False
    assert st["altitude_ft"] == 31100
    assert st["altitude_m"] == round(31100 * 0.3048)          # 英尺 → 米
    assert st["ground_speed_kmh"] == round(483.8 * 1.852)     # 节 → 公里/时
    assert st["heading_text"] == "正南"                       # 171.9° 落在正南区间
    assert st["registration"] == "B-32DP"
    assert st["aircraft_type"] == "A21N"


def test_live_state_on_ground(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (_STATE_GROUND, None))
    st = FO.live_state("CXA8106")["state"]
    assert st["on_ground"] is True
    assert st["altitude_m"] is None
    assert st["heading_text"] == "正东"


def test_live_state_empty(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: ({"ac": [], "total": 0}, None))
    res = FO.live_state("CXA8106")
    assert res["ok"] is False
    assert "没有查到" in res["error"]


def test_live_state_missing_coords(monkeypatch):
    payload = {"ac": [{"flight": "CXA8106", "alt_baro": 30000, "gs": 400}]}
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (payload, None))
    res = FO.live_state("CXA8106")
    assert res["ok"] is False
    assert "缺经纬度" in res["error"]


# ── 聚合 ────────────────────────────────────────────────────────────────────
def _fake_get_json(route_payload=_ROUTE_PAYLOAD, state_payload=_STATE_AIRBORNE):
    def _inner(url, timeout=FO._TIMEOUT):
        if "adsbdb" in url:
            return route_payload, None
        return state_payload, None
    return _inner


@pytest.fixture
def _cn_airports(monkeypatch):
    """站点表里有中文机场名时，播报必须用中文（真实部署就是这样）。"""
    def _stub(ap):
        if not ap:
            return ap
        code = (ap.get("iata") or "").upper()
        table = {"PKX": ("北京大兴国际机场", "北京"), "XMN": ("厦门高崎国际机场", "厦门")}
        if code in table:
            ap["name_cn"], ap["city_cn"] = table[code]
        return ap

    monkeypatch.setattr(FO, "_localize_airport", _stub)
    return _stub


def test_airline_cn_mapping():
    assert FO._airline_cn({"airline_icao": "CXA", "airline_iata": "MF", "airline_name": "Xiamen Airlines"}) == "厦门航空"
    assert FO._airline_cn({"airline_icao": "CES", "airline_iata": "MU", "airline_name": "China Eastern"}) == "东方航空"
    # 未知航司回退接口给的英文名，不编造
    assert FO._airline_cn({"airline_icao": "ZZZ", "airline_iata": "ZZ", "airline_name": "Unknown Air"}) == "Unknown Air"
    assert FO._airline_cn({}) == ""


def test_localize_airport_uses_station_table(monkeypatch):
    """IATA 三字码 → 中文机场名走声行自己的站点表；表里没有就保留英文。"""
    import sys
    import types

    stub = types.ModuleType("crud")
    stub.get_station_by_code = lambda code: (
        {"station_name": "武汉天河国际机场", "city": "武汉"} if code == "WUH" else None
    )
    monkeypatch.setitem(sys.modules, "crud", stub)

    ap = FO._localize_airport({"iata": "WUH", "name": "Wuhan Tianhe", "city": "Wuhan"})
    assert ap["name_cn"] == "武汉天河国际机场"
    assert ap["city_cn"] == "武汉"
    # 表里没有的机场保持原样
    other = FO._localize_airport({"iata": "PKX", "name": "Beijing Daxing", "city": "Beijing"})
    assert "name_cn" not in other


def test_query_open_status_merges_route_and_state(monkeypatch, _cn_airports):
    monkeypatch.setattr(FO, "_get_json", _fake_get_json())
    data = FO.query_open_status("MF8106")
    assert data["source"] == "open_adsb"
    assert data["ok"] is True
    # 与 variflight 结果形状兼容的字段
    assert data["detail"]["airline"] == "厦门航空"
    assert data["detail"]["dep"] == "PKX"
    assert data["detail"]["arr"] == "XMN"
    assert data["detail"]["status"] == "空中"
    assert data["punctuality"] is None
    loc = data["realtime_location"]
    assert loc["latitude"] == 30.178559 and loc["altitude"] == round(31100 * 0.3048)
    # 剩余距离/估算时间
    assert data["remaining_km"] and data["remaining_km"] > 500
    assert data["eta_minutes"] and data["eta_minutes"] > 0
    # 播报文本必须含关键事实 + 边界说明
    spoken = data["spoken"]
    assert "厦门" in spoken and "北京" in spoken
    assert "高度约" in spoken and "时速约" in spoken
    assert "估算" in spoken
    assert "登机口" in spoken and "查不到" in spoken
    assert "ADS-B" in data["limitations"]
    assert data["page_url"].endswith("MF8106.html")


def test_query_open_status_on_ground(monkeypatch, _cn_airports):
    monkeypatch.setattr(FO, "_get_json", _fake_get_json(state_payload=_STATE_GROUND))
    data = FO.query_open_status("MF8106")
    assert data["detail"]["status"] == "地面"
    assert "地面上" in data["spoken"]
    # 地面上不估时间
    assert data["eta_minutes"] is None


def test_query_open_status_route_only(monkeypatch, _cn_airports):
    """飞机查不到实时位置时，航线仍然要能播报，且如实说没查到位置。"""
    monkeypatch.setattr(FO, "_get_json", _fake_get_json(state_payload={"ac": [], "total": 0}))
    data = FO.query_open_status("MF8106")
    assert data["ok"] is True          # 有航线就算有结果
    assert data["realtime_location"] is None
    assert "没有查到" in data["spoken"]
    assert "厦门" in data["spoken"]


def test_query_open_status_nothing(monkeypatch):
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (None, "not_found"))
    data = FO.query_open_status("ZZ9999")
    assert data["ok"] is False
    assert data["error"]
    assert "没查到" in data["spoken"]


def test_candidate_callsigns():
    # IATA 二字码 → ICAO 呼号
    assert FO.candidate_callsigns("MU5102")[0] == "CES5102"
    assert FO.candidate_callsigns("MF8106")[0] == "CXA8106"
    # 数字开头的二字码（3U）不能被贪婪前缀吃掉
    assert "CSC8888" in FO.candidate_callsigns("3U8888")
    # 已经带 ICAO 呼号的原样保留
    assert "CES5102" in FO.candidate_callsigns("CES5102")
    # 补零变体也在候选里
    assert "CES05102" in FO.candidate_callsigns("MU5102")
    assert FO.candidate_callsigns("5102") == []


def test_state_found_without_route(monkeypatch):
    """adsbdb 没有这条航线时，靠 IATA→ICAO 呼号兜底也要能拿到实时位置。"""
    def _inner(url, timeout=FO._TIMEOUT):
        if "adsbdb" in url:
            return None, "not_found"
        if url.endswith("/CES05102"):      # 只有补零呼号才查得到
            return _STATE_AIRBORNE, None
        return {"ac": [], "total": 0}, None

    monkeypatch.setattr(FO, "_get_json", _inner)
    data = FO.query_open_status("MU5102")
    assert data["ok"] is True
    assert data["route"] is None
    assert data["realtime_location"] is not None
    assert "没查到这趟航班的起降机场" in data["spoken"]
    assert "高度约" in data["spoken"] and "时速约" in data["spoken"]
    # 没有目的地坐标就不许瞎估时间
    assert data["eta_minutes"] is None


def test_query_open_status_bad_flight_no():
    data = FO.query_open_status("随便说说")
    assert data["ok"] is False
    assert "格式不对" in data["spoken"]


def test_state_cache_avoids_second_request(monkeypatch):
    calls = {"n": 0}

    def _counting(url, timeout=FO._TIMEOUT):
        calls["n"] += 1
        return _STATE_AIRBORNE, None

    monkeypatch.setattr(FO, "_get_json", _counting)
    FO.live_state("CXA8106")
    FO.live_state("CXA8106")
    assert calls["n"] == 1, "实时位置应命中 45s 缓存，避免重复打接口"


# ── 路由层：飞常准不可用时自动兜底 ───────────────────────────────────────────
def test_route_falls_back_when_variflight_not_configured(monkeypatch):
    import routes.flights as F
    import variflight_client as V

    monkeypatch.setattr(V, "is_configured", lambda: False)
    monkeypatch.setattr(FO, "_get_json", _fake_get_json())
    resp = F.flight_status(flight_no="MF8106", date=None, dep=None, arr=None)
    data = resp["data"]
    assert data["source"] == "open_adsb"
    assert data["fallback_from"] == "variflight"
    assert "未配置" in data["fallback_reason"]
    assert data["detail"]["arr"] == "XMN"


def test_route_falls_back_when_variflight_out_of_balance(monkeypatch):
    """飞常准 403 余额不足（2026-12-29 实测）时必须落到开放数据，而不是只回一句报错。"""
    import routes.flights as F
    import variflight_client as V

    monkeypatch.setattr(V, "is_configured", lambda: True)

    def _boom(*a, **kw):
        raise V.VariflightAuthError("飞常准余额不足或账号停用（403）")

    monkeypatch.setattr(V, "query_flight_status", _boom)
    monkeypatch.setattr(FO, "_get_json", _fake_get_json())
    resp = F.flight_status(flight_no="MF8106", date=None, dep=None, arr=None)
    data = resp["data"]
    assert data["source"] == "open_adsb"
    assert "余额不足" in data["fallback_reason"]


def test_route_reports_error_when_fallback_also_empty(monkeypatch):
    import routes.flights as F
    import variflight_client as V

    monkeypatch.setattr(V, "is_configured", lambda: True)

    def _boom(*a, **kw):
        raise V.VariflightAuthError("飞常准余额不足（403）")

    monkeypatch.setattr(V, "query_flight_status", _boom)
    monkeypatch.setattr(FO, "_get_json", lambda url, timeout=FO._TIMEOUT: (None, "not_found"))
    resp = F.flight_status(flight_no="ZZ9999", date=None, dep=None, arr=None)
    data = resp["data"]
    assert data["source"] == "variflight"
    assert "开放数据兜底也没查到" in data["error"]


# ── Agent 工具层 ────────────────────────────────────────────────────────────
def test_agent_tool_speaks_open_source(monkeypatch):
    import agent.tools as T
    import routes.flights as F
    import variflight_client as V

    monkeypatch.setattr(V, "is_configured", lambda: False)
    monkeypatch.setattr(FO, "_get_json", _fake_get_json())
    raw = T._query_flight_status({"flight_no": "MF8106"})
    d = json.loads(raw)
    assert d["ok"] is True
    assert d["data"]["source"] == "open_adsb"
    assert "估算" in d["msg"] and "绝不能编造" in d["msg"]
    assert d["data"]["page_url"].endswith("MF8106.html")

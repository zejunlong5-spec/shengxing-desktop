"""出门前一站式简报：注册与降级（2026-12-29 新增）"""

import agent.tools as T


def test_departure_brief_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "departure_brief" in names
    assert T.get_tool_label("departure_brief")


def test_departure_brief_no_city():
    out = T._departure_brief({}, "")
    assert '"ok": false' in out
    assert "城市" in out


def test_departure_brief_unknown_city():
    out = T._departure_brief({"city": "不存在的城市"}, "")
    assert '"ok": false' in out


def test_departure_brief_falls_back_to_session_address(monkeypatch):
    """模型忘了传 city 时，应从会话定位的 address（如「武汉市」）里认出城市，而不是直接报错。"""
    import agent.session_store as SS
    import agenda.weather as W

    monkeypatch.setattr(SS, "get_session_location", lambda sid: {"lat": 30.5, "lon": 114.3, "address": "武汉市洪山区"})
    captured = {}

    def fake_fetch(city, **kwargs):
        captured["city"] = city
        return None  # 不联网，仅验证城市名解析

    monkeypatch.setattr(W, "fetch_departure_weather", fake_fetch)
    out = T._departure_brief({}, "session-addr-test")
    assert captured.get("city") == "武汉"
    assert "告诉我你在哪个城市" not in out


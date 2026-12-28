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

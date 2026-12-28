"""下一件事提醒 next_up（2026-12-29 新增）

依赖本地日程库（DB_PATH）。测试用 monkeypatch 替换 crud.get_events_by_date，
不碰真实用户数据库。
"""

import json
from datetime import date, datetime, timedelta

import agent.tools as T


def _mk(time_str, title):
    return {"title": title, "event_time": time_str, "event_date": date.today().isoformat()}


def test_next_up_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "next_up" in names
    assert T.get_tool_label("next_up")


def test_next_up_upcoming(monkeypatch):
    import crud
    now = datetime.now()
    later = (now + timedelta(hours=2)).strftime("%H:%M")
    monkeypatch.setattr(crud, "get_events_by_date", lambda d: [_mk(later, "开会")])
    out = T._next_up({}, "")
    d = json.loads(out)
    assert d["ok"] is True
    assert "开会" in d["msg"]
    assert "还有" in d["msg"]


def test_next_up_none_today(monkeypatch):
    import crud
    monkeypatch.setattr(crud, "get_events_by_date", lambda d: [])
    out = T._next_up({}, "")
    d = json.loads(out)
    assert d["ok"] is True
    assert "都没有日程" in d["msg"]


def test_next_up_tomorrow(monkeypatch):
    import crud
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    def fake(d):
        if d == tomorrow:
            return [_mk("08:30", "体检")]
        return []

    monkeypatch.setattr(crud, "get_events_by_date", fake)
    out = T._next_up({}, "")
    d = json.loads(out)
    assert d["ok"] is True
    assert "体检" in d["msg"]


def test_next_up_past_events_skipped(monkeypatch):
    import crud
    monkeypatch.setattr(crud, "get_events_by_date",
                        lambda d: [_mk("00:01", "早课")])
    out = T._next_up({}, "")
    d = json.loads(out)
    # 00:01 已过，应该落到「今天没有后续」分支，而不是报「还有 X 分钟」为负
    assert "早课" not in d["msg"] or "过完" in d["msg"] or "都没有" in d["msg"]

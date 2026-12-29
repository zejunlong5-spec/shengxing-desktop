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
    later_dt = now + timedelta(hours=2)
    # 事件必须「今天且还没到」：22:00 之后 +2h 会跨到明天，而 _mk 把日期写成今天，
    # 事件就会被判成已过，断言里的「还有」分支永远走不到（2026-12-29 22:20 实测失败）。
    # 跨午夜时钉在今天 23:59；23:59 之后今天已无可测时刻，跳过而不是假失败。
    if later_dt.date() != now.date():
        later_dt = now.replace(hour=23, minute=59, second=0, microsecond=0)
        if later_dt <= now:
            import pytest
            pytest.skip("今天已没有可测的未来时刻（23:59 之后）")
    later = later_dt.strftime("%H:%M")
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

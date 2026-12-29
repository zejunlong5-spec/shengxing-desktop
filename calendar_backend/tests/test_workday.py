"""query_workday / agenda.workday 测试 — 基准日期来自国务院 2026/2027 官方安排。

2026 春节：2/15-2/23 放假，2/14(六)、2/28(六) 补班，2/20(五)、2/23(一) 调休。
2027 元旦：1/1 放假。这些是库内置数据，测试锁住行为防回归。
"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agenda.workday import describe_day


def test_normal_workday():
    r = describe_day(date(2026, 12, 29))     # 周二
    assert r["available"] is True
    assert r["is_workday"] is True
    assert r["is_holiday"] is False
    assert "工作日" in r["text"]


def test_statutory_holiday():
    r = describe_day(date(2026, 10, 1))
    assert r["is_holiday"] is True
    assert r["is_workday"] is False
    assert r["holiday"] == "国庆节"
    assert "不用上班" in r["text"]


def test_new_year_2027():
    r = describe_day(date(2027, 1, 1))
    assert r["is_holiday"] is True
    assert r["holiday"] == "元旦"


def test_makeup_workday_saturday():
    """2026-02-28 周六但要上班（春节补班）——最容易搞错的一天。"""
    r = describe_day(date(2026, 2, 28))
    assert r["is_workday"] is True
    assert r["is_holiday"] is False
    assert r["holiday"] == "春节"
    assert "补班" in r["text"]


def test_in_lieu_weekday():
    """2026-02-20 周五调休放假。"""
    r = describe_day(date(2026, 2, 20))
    assert r["is_workday"] is False
    assert r["in_lieu"] is True
    assert "调休" in r["text"]


def test_plain_weekend():
    r = describe_day(date(2026, 12, 27))     # 周日，无节日
    assert r["is_workday"] is False
    assert r["is_holiday"] is True           # 周末也算休息日
    assert r["holiday"] == ""
    assert "周末" in r["text"]


def test_uncovered_year_graceful():
    r = describe_day(date(2035, 6, 1))
    assert r["available"] is False
    assert "查不了" in r["text"]


def test_tool_handler_via_execute():
    from agent.tools import execute_tool
    import json
    out = execute_tool("query_workday", {"date": "2026-02-28"})
    data = json.loads(out)
    assert data.get("ok") is True, out
    assert "补班" in data.get("msg", "")


def test_tool_handler_bad_date():
    from agent.tools import execute_tool
    import json
    out = execute_tool("query_workday", {"date": "明天"})
    data = json.loads(out)
    assert data.get("ok") is False


def test_tool_registered():
    from agent.tools import get_tool_names, get_tools, get_tool_label
    assert "query_workday" in get_tool_names()
    assert any(t["function"]["name"] == "query_workday" for t in get_tools())
    assert get_tool_label("query_workday") == "查询工作日/节假日"
"""找电脑里的文件 find_file（2026-12-29 新增）"""

import json

import agent.tools as T


def test_find_file_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "find_file" in names
    assert T.get_tool_label("find_file")


def test_find_file_hit(tmp_path):
    (tmp_path / "会议纪要-2026.txt").write_text("x", encoding="utf-8")
    (tmp_path / "无关.txt").write_text("y", encoding="utf-8")
    d = json.loads(T._find_file({"name": "会议纪要", "root": str(tmp_path)}, ""))
    assert d["ok"] is True
    assert d["data"]["count"] >= 1
    assert "会议纪要" in d["msg"]


def test_find_file_miss(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    d = json.loads(T._find_file({"name": "绝对不存在的名字ZZZ", "root": str(tmp_path)}, ""))
    assert d["ok"] is False
    assert "没找到" in d["msg"]


def test_find_file_needs_name():
    d = json.loads(T._find_file({}, ""))
    assert d["ok"] is False


def test_find_file_skips_dep_dirs(tmp_path):
    sub = tmp_path / "node_modules"
    sub.mkdir()
    (sub / "命中名字.txt").write_text("x", encoding="utf-8")
    d = json.loads(T._find_file({"name": "命中名字", "root": str(tmp_path)}, ""))
    # node_modules 应被跳过
    assert d["ok"] is False


def test_find_file_cross_drive_no_crash(tmp_path, monkeypatch):
    """跨盘符时 os.path.relpath 会抛 ValueError，绝不能把整个工具打崩（包内实测踩到过）。"""
    (tmp_path / "跨盘文件.txt").write_text("x", encoding="utf-8")
    import os as _os
    real_relpath = _os.path.relpath

    def boom(path, start=None):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(_os.path, "relpath", boom)
    d = json.loads(T._find_file({"name": "跨盘", "root": str(tmp_path)}, ""))
    assert d["ok"] is True
    assert "跨盘文件" in d["msg"]

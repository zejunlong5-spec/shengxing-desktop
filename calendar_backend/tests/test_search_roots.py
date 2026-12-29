"""找文件搜索根解析 search_roots（2026-12-29 新增）

背景：原来 find_file 写死扫 ~/Desktop、~/Documents、~/Downloads。
实测用户机器上桌面被重定向到 E:\\my_desktop、文档在 E:\\OneDrive\\文档，
三个写死目录里两个不存在/是空壳 → 「找文件」必然「没找到」，属于功能当摆设。
"""

import json
import os

import agent.tools as T
import search_roots as SR


# ── 默认根 ──────────────────────────────────────────────────────────────────
def test_default_roots_prefers_registry(monkeypatch, tmp_path):
    desk = tmp_path / "desk"
    desk.mkdir()
    doc = tmp_path / "doc"
    doc.mkdir()
    monkeypatch.setattr(SR, "_read_shell_folders",
                        lambda: {"desktop": str(desk), "documents": str(doc)})
    monkeypatch.setattr(SR, "_onedrive_candidates", lambda: [])
    monkeypatch.setattr(SR, "_db_dir", lambda: None)

    roots = SR.default_roots()
    # 注册表里的真实桌面/文档必须排最前（优先级高于 ~/Desktop 兜底）
    assert roots[0] == str(desk)
    assert roots[1] == str(doc)
    assert all(os.path.isdir(p) for p in roots)


def test_default_roots_skips_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(SR, "_read_shell_folders",
                        lambda: {"desktop": str(tmp_path / "不存在的桌面")})
    monkeypatch.setattr(SR, "_onedrive_candidates", lambda: [])
    monkeypatch.setattr(SR, "_db_dir", lambda: None)
    roots = SR.default_roots()
    assert str(tmp_path / "不存在的桌面") not in roots
    assert all(os.path.isdir(p) for p in roots)


def test_onedrive_candidates_probe_all_drive_letters():
    cands = SR._onedrive_candidates()
    drive_probes = [c for c in cands if len(c) == 11 and c[1:3] == ":\\"]
    assert len(drive_probes) >= 26, "必须探测每个盘符下的 X:\\OneDrive（实测本机在 E 盘）"
    assert any(c.lower().endswith("\\onedrive") for c in cands)


def test_read_shell_folders_returns_dict():
    """真机上必须能读出重定向后的桌面（读不到也不许抛异常）。"""
    folders = SR._read_shell_folders()
    assert isinstance(folders, dict)
    for role, path in folders.items():
        assert role in ("desktop", "documents", "downloads", "pictures")
        assert isinstance(path, str) and path


def test_default_roots_dedupes_same_dir(monkeypatch, tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    monkeypatch.setattr(SR, "_read_shell_folders",
                        lambda: {"desktop": str(a), "documents": str(a)})
    monkeypatch.setattr(SR, "_onedrive_candidates", lambda: [])
    monkeypatch.setattr(SR, "_db_dir", lambda: None)
    roots = SR.default_roots()
    assert roots.count(str(a)) == 1


# ── 自定义根 ────────────────────────────────────────────────────────────────
def test_custom_root_add_list_remove(tmp_path):
    d = tmp_path / "项目资料"
    d.mkdir()
    res = SR.add_custom_root(str(d), "项目资料")
    assert res["ok"] is True
    assert any(r["path"] == str(d) for r in SR.custom_roots())

    again = SR.add_custom_root(str(d))
    assert again["ok"] is True and again.get("already") is True

    bad = SR.add_custom_root(str(tmp_path / "没有这个目录"))
    assert bad["ok"] is False and "不存在" in bad["error"]

    assert SR.add_custom_root("C:\\Windows")["ok"] is False
    assert SR.add_custom_root("C:\\")["ok"] is False
    assert SR.add_custom_root("")["ok"] is False

    rm = SR.remove_custom_root(str(d))
    assert rm["ok"] is True
    assert not any(r["path"] == str(d) for r in SR.custom_roots())
    assert SR.remove_custom_root(str(d))["ok"] is False


def test_all_roots_puts_custom_first(tmp_path):
    d = tmp_path / "我的资料"
    d.mkdir()
    assert SR.add_custom_root(str(d))["ok"] is True
    try:
        roots = SR.all_roots()
        assert roots[0] == str(d)
    finally:
        SR.remove_custom_root(str(d))


# ── find_file 集成 ──────────────────────────────────────────────────────────
def test_find_file_searches_custom_root(tmp_path, monkeypatch):
    d = tmp_path / "我的资料"
    d.mkdir()
    (d / "会议纪要-2026.txt").write_text("x", encoding="utf-8")
    # 只让这个目录参与搜索：避免测试去扫用户真实磁盘（慢且不确定）
    monkeypatch.setattr(SR, "all_roots", lambda include_custom=True: [str(d)])
    raw = T._find_file({"name": "会议纪要"}, "")
    data = json.loads(raw)
    assert data["ok"] is True
    assert "会议纪要" in data["msg"]
    assert data["data"]["searched"]


def test_find_file_root_arg_must_exist(tmp_path):
    raw = T._find_file({"name": "x", "root": str(tmp_path / "没有这个目录")}, "")
    d = json.loads(raw)
    assert d["ok"] is False
    assert "不存在" in d["msg"]


def test_find_file_miss_suggests_adding_root(tmp_path):
    raw = T._find_file({"name": "绝对不存在ZZZ", "root": str(tmp_path)}, "")
    d = json.loads(raw)
    assert d["ok"] is False
    assert "没找到" in d["msg"]
    assert "常用搜索目录" in d["msg"]


def test_find_file_respects_max_depth(tmp_path):
    deep = tmp_path
    for i in range(12):
        deep = deep / f"层{i}"
    deep.mkdir(parents=True)
    (deep / "深层文件.txt").write_text("x", encoding="utf-8")
    raw = T._find_file({"name": "深层文件", "root": str(tmp_path)}, "")
    d = json.loads(raw)
    # 最多下探 8 层：第 12 层的文件不该被找到（防止全盘 rglob 卡死）
    assert d["ok"] is False


def test_find_file_matches_folder_names(tmp_path):
    d = tmp_path / "声行封面设计"
    d.mkdir()
    (d / "final.png").write_text("x", encoding="utf-8")
    raw = T._find_file({"name": "封面设计", "root": str(tmp_path)}, "")
    data = json.loads(raw)
    assert data["ok"] is True
    assert "文件夹" in data["msg"]
    assert data["data"]["files"][0]["is_dir"] is True


def test_new_tools_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "add_search_root" in names
    assert "remove_search_root" in names
    assert T.get_tool_label("add_search_root")
    assert T.get_tool_label("remove_search_root")
    assert "add_search_root" in T.get_tool_names()
    assert "remove_search_root" in T.get_tool_names()


def test_add_and_remove_tool_roundtrip(tmp_path):
    d = tmp_path / "工具测试目录"
    d.mkdir()
    added = json.loads(T._add_search_root({"path": str(d)}, ""))
    assert added["ok"] is True
    assert str(d) in added["msg"]
    removed = json.loads(T._remove_search_root({"path": str(d)}, ""))
    assert removed["ok"] is True
    # 再删一次必须如实说不在里面
    again = json.loads(T._remove_search_root({"path": str(d)}, ""))
    assert again["ok"] is False


def test_add_tool_rejects_bad_path(tmp_path):
    bad = json.loads(T._add_search_root({"path": str(tmp_path / "没有")}, ""))
    assert bad["ok"] is False
    assert "不存在" in bad["msg"]

"""念本地文件 read_file（2026-12-29 新增，2026-12-29 晚补 PDF/Word）

文本类直读、HTML 去标签、图片走本地 OCR；
PDF / Word 走 file_readers（pypdf → PyMuPDF 兜底 / python-docx），读不了时如实说原因。
"""

import json
import os

import agent.tools as T


def test_read_file_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "read_file" in names
    assert T.get_tool_label("read_file")


def test_read_file_txt(tmp_path):
    p = tmp_path / "通知.txt"
    p.write_text("明天上午九点开会，地点在三楼会议室。", encoding="utf-8")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is True
    assert "三楼会议室" in d["msg"]


def test_read_file_gbk(tmp_path):
    p = tmp_path / "gbk.txt"
    p.write_bytes("中文编码测试：会议纪要".encode("gbk"))
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is True
    assert "会议纪要" in d["msg"]


def test_read_file_html_strips_tags(tmp_path):
    p = tmp_path / "a.html"
    p.write_text("<html><style>.a{color:red}</style><body><p>正文在这里</p></body></html>",
                 encoding="utf-8")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is True
    assert "正文在这里" in d["msg"]
    assert "color" not in d["msg"]


def test_read_file_broken_pdf_reports_honestly(tmp_path):
    """坏掉的 PDF 不再是「暂时读不了」，而是如实说打不开。"""
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 fake")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is False
    assert "PDF" in d["msg"]
    assert "打不开" in d["msg"]


def test_read_file_missing(tmp_path):
    d = json.loads(T._read_file({"path": str(tmp_path / "nope.txt")}, ""))
    assert d["ok"] is False
    assert "没找到" in d["msg"]


def test_read_file_truncates(tmp_path):
    p = tmp_path / "long.txt"
    p.write_text("啊" * 3000, encoding="utf-8")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is True
    assert d["data"]["truncated"] is True
    assert d["data"]["chars"] == 3000


def test_read_file_unknown_ext(tmp_path):
    p = tmp_path / "x.xyz"
    p.write_text("x", encoding="utf-8")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is False

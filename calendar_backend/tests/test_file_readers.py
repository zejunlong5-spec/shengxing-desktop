"""file_readers：PDF / Word 文本抽取（2026-12-29 接入开源解析库）

覆盖：
  - 有文字层的 PDF（pypdf 首选 / PyMuPDF 兜底）
  - .docx 段落 + 表格，且保持阅读顺序
  - .doc：真 OLE 老格式如实拒绝；内容其实是 docx 的照读
  - 加密 PDF、损坏 PDF/Word、未知扩展名
  - 扫描件 PDF（无文字层）走本地 OCR 兜底
  - 解析组件缺失时如实说「没装好」，不假装读到
  - read_file 工具层接线（msg / payload）
"""

import io
import json
import sys

import pytest

import agent.tools as T
import file_readers as FR


# ── 造样本 ────────────────────────────────────────────────────────────────
def _make_pdf(path, text="SHENGXING TEST PAGE", pages=1):
    fitz = FR._import_pymupdf()
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 100), f"{text} {i + 1}", fontsize=14)
    doc.save(str(path))
    doc.close()
    return str(path)


def _make_scanned_pdf(path, text="HELLO 123"):
    """没有文字层的扫描件：页面里只有一张画了字的图。"""
    fitz = FR._import_pymupdf()
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (600, 200), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=48)
    except TypeError:  # 老版 Pillow 没有 size 参数
        font = ImageFont.load_default()
    draw.text((20, 60), text, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    doc = fitz.open()
    page = doc.new_page(width=600, height=200)
    page.insert_image(fitz.Rect(0, 0, 600, 200), stream=buf.getvalue())
    doc.save(str(path))
    doc.close()
    return str(path)


def _make_docx(path):
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_paragraph("第一段：明天上午九点开会")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "地点"
    table.cell(0, 1).text = "三楼会议室"
    doc.add_paragraph("最后一段：记得带身份证")
    doc.save(str(path))
    return str(path)


# ── 能力探测 ──────────────────────────────────────────────────────────────
def test_engines_present_in_this_env():
    assert FR.pdf_engine() in ("pypdf", "pymupdf")
    assert FR.docx_available() is True


# ── PDF ───────────────────────────────────────────────────────────────────
def test_pdf_with_text_layer(tmp_path):
    p = _make_pdf(tmp_path / "a.pdf", pages=2)
    res = FR.read_document(p)
    assert res["ok"] is True, res["error"]
    assert "SHENGXING TEST PAGE 1" in res["text"]
    assert "SHENGXING TEST PAGE 2" in res["text"]
    assert res["kind"] == "pdf"
    assert res["engine"] in ("pypdf", "pymupdf")
    assert res["pages"] == 2


def test_pdf_encrypted_reports_honestly(tmp_path):
    fitz = FR._import_pymupdf()
    p = tmp_path / "lock.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "secret", fontsize=14)
    doc.save(str(p), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    doc.close()
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "encrypted"
    assert "密码" in res["error"]


def test_pdf_broken_reports_honestly(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"%PDF-1.4 this is not a real pdf")
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] in ("broken", "empty")
    assert res["error"]


def test_pdf_scanned_falls_back_to_ocr(tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    p = _make_scanned_pdf(tmp_path / "scan.pdf")
    res = FR.read_document(p)
    assert res["ok"] is True, res["error"]
    assert "扫描件" in (res["note"] or "")
    assert res["text"].strip()


def test_pdf_no_engine_reports_honestly(tmp_path, monkeypatch):
    p = tmp_path / "a.pdf"
    p.write_bytes(b"%PDF-1.4")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    monkeypatch.setitem(sys.modules, "fitz", None)
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "no_engine"
    assert "没装好" in res["error"]


# ── Word ──────────────────────────────────────────────────────────────────
def test_docx_paragraphs_and_tables_in_order(tmp_path):
    p = _make_docx(tmp_path / "a.docx")
    res = FR.read_document(p)
    assert res["ok"] is True, res["error"]
    assert "第一段：明天上午九点开会" in res["text"]
    assert "三楼会议室" in res["text"]
    assert "最后一段：记得带身份证" in res["text"]
    # 顺序：段落 → 表格 → 段落
    assert res["text"].index("第一段") < res["text"].index("三楼会议室")
    assert res["text"].index("三楼会议室") < res["text"].index("最后一段")
    assert res["engine"] == "python-docx"


def test_doc_ole_refused_with_advice(tmp_path):
    p = tmp_path / "old.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 64)
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "unsupported"
    assert "另存" in res["error"]


def test_doc_that_is_really_docx_is_read(tmp_path):
    p = tmp_path / "fake.doc"
    _make_docx(p)
    res = FR.read_document(str(p))
    assert res["ok"] is True, res["error"]
    assert "三楼会议室" in res["text"]


def test_docx_broken_reports_honestly(tmp_path):
    p = tmp_path / "bad.docx"
    p.write_bytes(b"definitely not a zip")
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "broken"


def test_docx_no_engine_reports_honestly(tmp_path, monkeypatch):
    p = tmp_path / "a.docx"
    _make_docx(p)
    monkeypatch.setitem(sys.modules, "docx", None)
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "no_engine"
    assert "没装好" in res["error"]


def test_unknown_ext(tmp_path):
    p = tmp_path / "a.xyz"
    p.write_text("x", encoding="utf-8")
    res = FR.read_document(str(p))
    assert res["ok"] is False
    assert res["error_code"] == "unsupported"


# ── 工具层接线 ────────────────────────────────────────────────────────────
def test_read_file_reads_pdf(tmp_path):
    p = _make_pdf(tmp_path / "通知.pdf", text="MEETING AT NINE")
    d = json.loads(T._read_file({"path": p}, ""))
    assert d["ok"] is True, d["msg"]
    assert "通知.pdf" in d["msg"]
    assert "MEETING AT NINE" in d["msg"]
    assert d["data"]["kind"] == "pdf"
    assert d["data"]["engine"] in ("pypdf", "pymupdf")


def test_read_file_reads_docx(tmp_path):
    p = _make_docx(tmp_path / "纪要.docx")
    d = json.loads(T._read_file({"path": p}, ""))
    assert d["ok"] is True, d["msg"]
    assert "三楼会议室" in d["msg"]
    assert d["data"]["kind"] == "word"


def test_read_file_pdf_error_is_spoken_not_faked(tmp_path):
    p = tmp_path / "lock.pdf"
    p.write_bytes(b"%PDF-1.4 not really")
    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is False
    # 必须说清原因，并且绝不假装念出了内容
    assert any(k in d["msg"] for k in ("打不开", "没装好", "密码", "没认出"))
    assert "内容是" not in d["msg"]

"""PDF / Word 文本抽取 —— 让「念念这个文件」真的能读 PDF 和 Word。

背景（2026-12-29 实测）：
  agent/tools.py 的 _read_file 对 .pdf/.docx/.doc 直接回「暂时读不了」，
  而 PyMuPDF(fitz) / python-docx 早就装在开发环境和打包运行时里，
  全仓库却没有任何一行 import —— 依赖装了、功能当摆设。
  本模块把这两个开源库真正接上（新增 pypdf 作为 PDF 首选引擎）。

解析优先级（全部离线、不需要任何 key、不联网）：
  PDF  : pypdf（BSD-3，纯 Python，新增） → PyMuPDF/fitz（已随包，兜底）
  DOCX : python-docx（MIT，已随包）
  DOC  : 老二进制 OLE 格式 python-docx 读不了 → 明确让用户另存成 docx/txt
         （扩展名是 .doc 但内容其实是 docx/zip 的，按 docx 读）
  扫描件 PDF（没有文字层）：用已有的本地 OCR 逐页认字（最多 3 页），
         认不出就如实说，绝不假装读到了。

对外接口：
  read_document(path) -> dict
    {ok, kind, text, chars, pages, pages_read, engine, note, error, error_code}
  pdf_engine()      -> "pypdf" | "pymupdf" | None
  docx_available()  -> bool
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from loguru import logger

# 兜底上限：避免一本几百页的 PDF 把内存和说话时间拖爆
MAX_CHARS = 200_000
MAX_PAGES = 200
OCR_MAX_PAGES = 3


class _DocError(Exception):
    """内部错误，带 error_code 和给用户听的话。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ── 能力探测（巡检和文案用）───────────────────────────────────────────────
def _import_pymupdf():
    """优先用新名字 pymupdf，老名字 fitz 在 2.x 里会发 FutureWarning。"""
    try:
        import pymupdf
        return pymupdf
    except Exception:
        import fitz
        return fitz


def pdf_engine() -> Optional[str]:
    """返回可用的 PDF 文本引擎名，都没有返回 None。"""
    try:
        import pypdf  # noqa: F401
        return "pypdf"
    except Exception:
        pass
    try:
        _import_pymupdf()
        return "pymupdf"
    except Exception:
        return None


def docx_available() -> bool:
    try:
        import docx  # noqa: F401
        return True
    except Exception:
        return False


def _clean(text: str) -> str:
    """压掉多余空行和不可见字符，念出来不结巴。"""
    if not text:
        return ""
    text = text.replace("\u00a0", " ").replace("\x00", "")
    out: List[str] = []
    blank = 0
    for ln in text.splitlines():
        ln = ln.rstrip()
        if not ln.strip():
            blank += 1
            if blank >= 2:
                continue
        else:
            blank = 0
        out.append(ln)
    return "\n".join(out).strip()


def _looks_like_zip(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"PK"
    except Exception:
        return False


def _looks_like_ole(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\xd0\xcf\x11\xe0"
    except Exception:
        return False


# ── PDF ───────────────────────────────────────────────────────────────────
def _pdf_with_pypdf(path: str) -> Dict[str, Any]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    if getattr(reader, "is_encrypted", False):
        try:
            ok = reader.decrypt("")  # 空密码：很多「加密」其实只是权限限制
        except Exception:
            ok = 0
        if not ok:
            raise _DocError("encrypted", "这个 PDF 有密码保护，我读不了。"
                                       "可以先在阅读器里去掉密码再让我念")

    try:
        total = len(reader.pages)
    except Exception as e:
        raise _DocError("broken", f"这个 PDF 打不开（{e}），可能损坏了")

    parts: List[str] = []
    read_pages = 0
    failed = 0
    for i in range(min(total, MAX_PAGES)):
        try:
            t = reader.pages[i].extract_text() or ""
        except Exception as e:
            failed += 1
            logger.warning(f"pypdf 第 {i + 1} 页抽取失败: {e}")
            continue
        read_pages += 1
        if t.strip():
            parts.append(t)
        if sum(len(p) for p in parts) >= MAX_CHARS:
            break

    return {"text": _clean("\n".join(parts)), "pages": total,
            "pages_read": read_pages, "engine": "pypdf", "failed_pages": failed}


def _pdf_with_fitz(path: str) -> Dict[str, Any]:
    fitz = _import_pymupdf()

    doc = fitz.open(path)
    try:
        if doc.is_encrypted:
            raise _DocError("encrypted", "这个 PDF 有密码保护，我读不了。"
                                       "可以先在阅读器里去掉密码再让我念")
        total = doc.page_count
        parts: List[str] = []
        read_pages = 0
        failed = 0
        for i in range(min(total, MAX_PAGES)):
            try:
                t = doc.load_page(i).get_text() or ""
            except Exception as e:
                failed += 1
                logger.warning(f"fitz 第 {i + 1} 页抽取失败: {e}")
                continue
            read_pages += 1
            if t.strip():
                parts.append(t)
            if sum(len(p) for p in parts) >= MAX_CHARS:
                break
        return {"text": _clean("\n".join(parts)), "pages": total,
                "pages_read": read_pages, "engine": "pymupdf", "failed_pages": failed}
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _ocr_scanned_pdf(path: str, max_pages: int = OCR_MAX_PAGES) -> Dict[str, Any]:
    """扫描件兜底：把前几页渲染成图，用已有本地 OCR 认字。

    返回 {text, pages_read, error}；error 非空表示这条路走不通。
    """
    try:
        fitz = _import_pymupdf()
    except Exception as e:
        return {"text": "", "pages_read": 0, "error": f"渲染组件没装好（{e}）"}
    try:
        import io

        import numpy as np
        from PIL import Image
    except Exception as e:
        return {"text": "", "pages_read": 0, "error": f"图像库没装好（{e}）"}
    try:
        from routes.vision import _get_ocr, ocr_missing_reason
    except Exception as e:
        return {"text": "", "pages_read": 0, "error": f"文字识别模块没加载上（{e}）"}

    ocr = _get_ocr()
    if ocr is None:
        return {"text": "", "pages_read": 0,
                "error": f"这台电脑的文字识别组件没装好（{ocr_missing_reason()}）"}

    doc = fitz.open(path)
    parts: List[str] = []
    read_pages = 0
    try:
        for i in range(min(doc.page_count, max_pages)):
            try:
                pix = doc.load_page(i).get_pixmap(dpi=150)
                img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                result, _ = ocr(np.array(img))
            except Exception as e:
                logger.warning(f"扫描件第 {i + 1} 页认字失败: {e}")
                continue
            read_pages += 1
            parts.append("".join(str(it[1]) for it in (result or []) if len(it) > 1))
    finally:
        try:
            doc.close()
        except Exception:
            pass
    return {"text": _clean("\n".join(parts)), "pages_read": read_pages, "error": None}


def _read_pdf(path: str) -> Dict[str, Any]:
    engines = []
    try:
        import pypdf  # noqa: F401
        engines.append(_pdf_with_pypdf)
    except Exception:
        pass
    try:
        _import_pymupdf()
        engines.append(_pdf_with_fitz)
    except Exception:
        pass
    if not engines:
        return _fail("no_engine", "这台电脑的 PDF 解析组件没装好（pypdf 和 PyMuPDF 都没装上）。"
                                  "重新安装声行可以修复，其他功能不受影响", kind="pdf")

    res: Optional[Dict[str, Any]] = None
    err: Optional[str] = None
    hard: Optional[_DocError] = None
    for fn in engines:
        try:
            res = fn(path)
            break
        except _DocError as e:
            if e.code == "encrypted":
                return _fail(e.code, e.message, kind="pdf")
            hard = e  # 「坏了」类的错：再试下一个引擎
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            logger.warning(f"PDF 引擎 {fn.__name__} 失败: {err}")

    if res is None:
        if hard is not None:
            return _fail(hard.code, hard.message, kind="pdf")
        return _fail("broken", f"这个 PDF 打不开（{err or '未知错误'}），可能损坏了", kind="pdf")

    text = res.get("text") or ""
    note = ""
    pages = res.get("pages") or 0
    read_pages = res.get("pages_read") or 0
    if pages and read_pages and read_pages < pages:
        note = f"文件一共 {pages} 页，只读了前 {read_pages} 页"

    if not text.strip():
        # 没有文字层 → 多半是扫描件，走本地 OCR 兜底
        ocr_res = _ocr_scanned_pdf(path)
        if ocr_res.get("error"):
            return _fail("empty", f"这个 PDF 里没有文字层（多半是扫描图片），"
                                  f"而{ocr_res['error']}。重新安装声行可以修复",
                         kind="pdf", pages=pages, engine=res.get("engine"))
        text = ocr_res.get("text") or ""
        if not text.strip():
            return _fail("empty", f"这个 PDF 是扫描图片，我用文字识别看了前 "
                                  f"{ocr_res.get('pages_read') or 0} 页，但没认出字来。"
                                  "可能是纯图形，或者字太模糊",
                         kind="pdf", pages=pages, engine=res.get("engine"))
        note = (f"扫描件，我用文字识别读了前 {ocr_res.get('pages_read')} 页"
                + (f"（全文 {pages} 页）" if pages else ""))

    return {"ok": True, "kind": "pdf", "text": text, "chars": len(text),
            "pages": pages, "pages_read": read_pages, "engine": res.get("engine"),
            "note": note, "error": None, "error_code": None}


# ── Word ──────────────────────────────────────────────────────────────────
def _docx_text(path: str) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(path)
    parts: List[str] = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            try:
                t = (Paragraph(child, doc).text or "").strip()
            except Exception:
                continue
            if t:
                parts.append(t)
        elif tag == "tbl":
            try:
                tbl = Table(child, doc)
            except Exception:
                continue
            for row in tbl.rows:
                try:
                    cells = [(c.text or "").strip().replace("\n", " ") for c in row.cells]
                except Exception:
                    continue
                line = "，".join(x for x in cells if x)
                if line:
                    parts.append(line)
    return _clean("\n".join(parts))


def _read_word(path: str, ext: str) -> Dict[str, Any]:
    if not docx_available():
        return _fail("no_engine", "这台电脑的 Word 解析组件没装好（python-docx 没装上）。"
                                  "重新安装声行可以修复，其他功能不受影响", kind="word")

    if ext == ".doc" and _looks_like_ole(path):
        return _fail("unsupported", "这是老版 Word（.doc）格式，我读不了。"
                                    "用 Word 或 WPS 另存成 .docx 或 .txt 再让我念",
                     kind="word")
    if ext == ".doc" and not _looks_like_zip(path):
        return _fail("unsupported", "这个 .doc 我认不出格式（既不是老版 Word 也不是 docx）。"
                                    "用 Word 或 WPS 另存成 .docx 或 .txt 再让我念",
                     kind="word")

    try:
        text = _docx_text(path)
    except Exception as e:
        logger.warning(f"读 Word 失败: {e}")
        return _fail("broken", f"这个 Word 文件打不开（{e}），可能损坏了，或者格式和扩展名对不上",
                     kind="word")

    if not text.strip():
        return _fail("empty", "这个 Word 文件里没有文字（可能只有图片或表格框）", kind="word")

    return {"ok": True, "kind": "word", "text": text, "chars": len(text),
            "pages": None, "pages_read": None, "engine": "python-docx",
            "note": "", "error": None, "error_code": None}


# ── 对外 ──────────────────────────────────────────────────────────────────
def _fail(code: str, message: str, kind: str = "", pages: Optional[int] = None,
          engine: Optional[str] = None) -> Dict[str, Any]:
    return {"ok": False, "kind": kind, "text": "", "chars": 0, "pages": pages,
            "pages_read": None, "engine": engine, "note": "",
            "error": message, "error_code": code}


def read_document(path: str) -> Dict[str, Any]:
    """读 PDF / Word 的文字。

    成功：ok=True，text 是全文（调用方自己截断念多少）。
    失败：ok=False，error 是可以直接念给用户听的话，error_code 便于测试和巡检分类。
    """
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            return _read_pdf(path)
        if ext in (".docx", ".doc"):
            return _read_word(path, ext)
        return _fail("unsupported", f"不认识这种文件类型（{ext}）")
    except Exception as e:  # 兜底：绝不让异常把工具炸掉
        logger.warning(f"read_document 未预期异常: {type(e).__name__}: {e}")
        return _fail("broken", f"读这个文件时出错了（{e}），稍后再试")

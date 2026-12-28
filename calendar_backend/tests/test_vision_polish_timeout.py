"""屏幕读取：OCR 润色超时降级。

实测该 provider 单次润色可达 16s，而读屏是"按一下就等"的交互。这里锁住两条：
1. 压缩函数会丢掉单字符图标碎片（否则念出来是"箭头、字母、数字"的噪音）；
2. 润色超时不会拖住接口，直接用 OCR 原文返回。
"""
from __future__ import annotations

import asyncio
import base64

import pytest

from routes import vision


def _req() -> vision.ReadScreenReq:
    png = base64.b64encode(b"fake-image-bytes").decode()
    return vision.ReadScreenReq(image=png)


def test_compact_ocr_text_drops_icon_fragments():
    raw = "页面标题\n→\nα\n8\n正文第一行内容\n·\n正文第二行内容\n"
    assert vision._compact_ocr_text(raw) == "页面标题，正文第一行内容，正文第二行内容"


def test_compact_ocr_text_respects_limit():
    raw = "\n".join(f"这是第{i}行足够长的内容" for i in range(50))
    assert len(vision._compact_ocr_text(raw, limit=60)) == 60


@pytest.mark.asyncio
async def test_read_screen_falls_back_when_polish_times_out(monkeypatch):
    """润色卡住时接口必须秒回 OCR 原文，而不是无限等。"""
    ocr_text = (
        "屏幕上的第一行真实文字内容写得长一些\n"
        "屏幕上的第二行真实文字内容也写得长一些"
    )

    async def fake_ocr(_image_bytes):
        return ocr_text

    async def slow_polish(_text, _prompt):
        await asyncio.sleep(5)
        return "润色结果不该出现在这条路径"

    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)
    monkeypatch.setattr(vision, "_ocr_polish", slow_polish)
    monkeypatch.setattr(vision, "_POLISH_TIMEOUT_S", 0.1)

    loop = asyncio.get_running_loop()
    started = loop.time()
    resp = await vision.read_screen(_req())
    elapsed = loop.time() - started

    assert resp["data"]["source"] == "ocr_local"
    assert resp["data"]["text"] == (
        "屏幕上的第一行真实文字内容写得长一些，屏幕上的第二行真实文字内容也写得长一些"
    )
    assert elapsed < 1.0, f"超时降级没有生效，耗时 {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_read_screen_uses_polished_text_when_fast(monkeypatch):
    """润色在时限内返回时，仍应优先用润色结果。"""

    async def fake_ocr(_image_bytes):
        return (
            "屏幕上的第一行真实文字内容写得长一些\n"
            "屏幕上的第二行真实文字内容也写得长一些"
        )

    async def fast_polish(_text, _prompt):
        return "这是润色后的自然口语播报。"

    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)
    monkeypatch.setattr(vision, "_ocr_polish", fast_polish)
    monkeypatch.setattr(vision, "_POLISH_TIMEOUT_S", 6.0)

    resp = await vision.read_screen(_req())
    assert resp["data"]["text"] == "这是润色后的自然口语播报。"

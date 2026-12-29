"""识物路由（/api/vision/recognize-object）测试。

流程：先本地解二维码（命中返回 kind=qr）→ 否则调视觉大模型（kind=object）→
模型失败降级本地 YOLOX 离线识物（source=local_detect / local_scene，可叠加 OCR）→
本地场景描述也用不了才退回纯 OCR 降级，全都不行返回 503。
视觉大模型与本地检测都用 monkeypatch 替身，不花额度、不依赖模型文件。
"""
from __future__ import annotations

import base64
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import routes.vision as vision_routes


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(vision_routes.router)
    return TestClient(app)


def _qr_png(text: str) -> bytes:
    import cv2
    import numpy as np

    qr = cv2.QRCodeEncoder_create().encode(text)
    size = 360
    qr = cv2.resize(qr, (size, size), interpolation=cv2.INTER_NEAREST)
    canvas = np.full((size + 80, size + 80), 255, dtype=np.uint8)
    canvas[40:40 + size, 40:40 + size] = qr
    buf = io.BytesIO()
    Image.fromarray(canvas).convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _blank_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 240), "white").save(buf, format="PNG")
    return buf.getvalue()


def _data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


def _ean13_png(code12: str = "690123456789") -> bytes:
    """用纯 PIL 画一个标准 EAN-13 条码（不依赖 python-barcode 包）。"""
    from PIL import ImageDraw

    L = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split()
    G = "0100111 0110011 0011011 0100001 0011101 0111001 0000101 0010001 0001001 0010111".split()
    R = "1110010 1100110 1101100 1000010 1011100 1001110 1010000 1000100 1001000 1110100".split()
    PAR = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]
    s = sum((int(c) if i % 2 == 0 else 3 * int(c)) for i, c in enumerate(code12))
    code = code12 + str((10 - s % 10) % 10)
    bits = "101"
    for i, d in enumerate(code[1:7]):
        bits += L[int(d)] if PAR[int(code[0])][i] == "L" else G[int(d)]
    bits += "01010" + "".join(R[int(d)] for d in code[7:]) + "101"
    w, h, quiet = 3, 180, 10
    img = Image.new("RGB", ((len(bits) + quiet * 2) * w, h + 60), "white")
    dr = ImageDraw.Draw(img)
    for i, ch in enumerate(bits):
        if ch == "1":
            dr.rectangle([quiet * w + i * w, 30, quiet * w + i * w + w - 1, 30 + h], fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_qr_still_local_and_no_model_call(client, monkeypatch):
    async def _fail(*a, **k):
        raise AssertionError("二维码图片不应调用视觉大模型")

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_qr_png("https://example.com/sx?from=qr"))})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is True
    assert data["kind"] == "qr"
    assert data["qr_kind"] == "link"
    assert data["source"] == "local_qr"
    assert data["text"] == "https://example.com/sx?from=qr"


def test_qr_text_kind(client):
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_qr_png("声行识物测试：三号楼302室"))})
    data = r.json()["data"]
    assert data["kind"] == "qr"
    assert data["qr_kind"] == "text"


def test_object_uses_vision_model(client, monkeypatch):
    seen = {}

    async def _fake_vlm(image_b64, prompt, **kwargs):
        seen["image"] = image_b64
        seen["prompt"] = prompt
        seen["kwargs"] = kwargs
        return "一盒白色的感冒药，盒子上写着复方氨酚烷胺片，一次吃一粒，一天两次。"

    monkeypatch.setattr(vision_routes, "chat_with_image", _fake_vlm)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_blank_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is True
    assert data["kind"] == "object"
    assert data["source"] == "vlm_cloud"
    assert "感冒药" in data["text"]
    assert seen["image"].startswith("data:image/png;base64,")
    assert seen["kwargs"].get("provider") == "zhipu"


def test_vlm_failure_uses_local_detect_when_items_found(client, monkeypatch):
    """云端挂了 → 本地 YOLOX 检出物品，source=local_detect，并带结构化 items。"""
    async def _fail(*a, **k):
        raise RuntimeError("network down")

    def _fake_scene(_bytes):
        return {
            "available": True,
            "detect_available": True,
            "items": [{"label": "狗", "score": 0.85, "position": "正前方", "distance": "离你很近"}],
            "brightness": {"level": "normal", "mean": 120.0, "text": "光线正常"},
            "color": {"rgb": [120, 130, 80], "name": "绿色"},
            "text": "我看到：狗（正前方，离你很近）。光线正常，主色是绿色。",
        }

    async def _no_ocr(_bytes):
        return ""

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    monkeypatch.setattr(vision_routes, "_describe_scene_local", _fake_scene)
    monkeypatch.setattr(vision_routes, "_try_ocr_local", _no_ocr)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_blank_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["kind"] == "object"
    assert data["source"] == "local_detect"
    assert "狗" in data["text"]
    assert data["items"][0]["label"] == "狗"
    assert data["color"]["name"] == "绿色"


def test_vlm_failure_local_scene_plus_ocr(client, monkeypatch):
    """没检出物品但能说清明暗/主色，同时 OCR 读出文字 → source=local_scene+ocr。"""
    async def _fail(*a, **k):
        raise RuntimeError("network down")

    def _fake_scene(_bytes):
        return {
            "available": True,
            "detect_available": True,
            "items": [],
            "brightness": {"level": "dark", "mean": 20.0, "text": "画面偏暗，光线不足"},
            "color": {"rgb": [10, 10, 10], "name": "黑色"},
            "text": "没认出常见的物品。画面偏暗，光线不足，主色是黑色。",
        }

    async def _fake_ocr(_bytes):
        return "布洛芬缓释胶囊 0.3g 一次一粒"

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    monkeypatch.setattr(vision_routes, "_describe_scene_local", _fake_scene)
    monkeypatch.setattr(vision_routes, "_try_ocr_local", _fake_ocr)
    r = client.post("/api/vision/recognize-object", json={"image": base64.b64encode(_blank_png()).decode()})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["source"] == "local_scene+ocr"
    assert "布洛芬" in data["text"]
    assert "光线不足" in data["text"]


def test_vlm_failure_scene_unavailable_falls_back_to_ocr(client, monkeypatch):
    """本地场景描述也用不了（图片解不开）→ 仍按老路只报 OCR 文字。"""
    async def _fail(*a, **k):
        raise RuntimeError("network down")

    async def _fake_ocr(_bytes):
        return "布洛芬缓释胶囊 0.3g 一次一粒"

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    monkeypatch.setattr(vision_routes, "_describe_scene_local", lambda _b: None)
    monkeypatch.setattr(vision_routes, "_try_ocr_local", _fake_ocr)
    r = client.post("/api/vision/recognize-object", json={"image": base64.b64encode(_blank_png()).decode()})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["kind"] == "object"
    assert data["source"] == "ocr_local_fallback"
    assert "识物需要联网" in data["text"]
    assert "布洛芬" in data["text"]


def test_vlm_and_ocr_both_fail_returns_503(client, monkeypatch):
    async def _fail(*a, **k):
        raise RuntimeError("network down")

    async def _empty_ocr(_bytes):
        return ""

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    monkeypatch.setattr(vision_routes, "_describe_scene_local", lambda _b: None)
    monkeypatch.setattr(vision_routes, "_try_ocr_local", _empty_ocr)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_blank_png())})
    assert r.status_code == 503
    assert "联网" in r.json()["detail"]


def test_unreliable_model_text_friendly_fallback(client, monkeypatch):
    async def _garbage(*a, **k):
        return "图片里写着“看不清”的提示，下面还有“看不清”的字样，第三行还是“看不清”三个字。"

    monkeypatch.setattr(vision_routes, "chat_with_image", _garbage)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_blank_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["source"] == "vlm_cloud"
    assert "没看清" in data["text"]


def test_invalid_base64_rejected(client):
    r = client.post("/api/vision/recognize-object", json={"image": "这不是base64!!"})
    assert r.status_code == 400


def test_decode_qr_endpoint_also_reads_ean13_barcode(client):
    r = client.post("/api/vision/decode-qr", json={"image": _data_url(_ean13_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is True
    assert data["kind"] == "barcode"
    assert data["format"] == "EAN-13"
    assert data["text"] == "6901234567892"


def test_recognize_object_barcode_combines_vlm_packaging_text(client, monkeypatch):
    seen = {}

    async def _fake_vlm(image_b64, prompt, **kwargs):
        seen["prompt"] = prompt
        return "金龙鱼调和油，五升装。"

    monkeypatch.setattr(vision_routes, "chat_with_image", _fake_vlm)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_ean13_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["kind"] == "barcode"
    assert data["barcode"] == "6901234567892"
    assert data["barcode_format"] == "商品条码 EAN-13"
    assert "6901234567892" in data["text"]
    assert "金龙鱼调和油，五升装" in data["text"]
    assert data["source"] == "local_barcode+vlm_cloud"
    assert "6901234567892" in seen["prompt"]


def test_recognize_object_barcode_offline_still_returns_digits(client, monkeypatch):
    async def _fail(*a, **k):
        raise RuntimeError("offline")

    monkeypatch.setattr(vision_routes, "chat_with_image", _fail)
    r = client.post("/api/vision/recognize-object", json={"image": _data_url(_ean13_png())})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["kind"] == "barcode"
    assert data["source"] == "local_barcode"
    assert "6901234567892" in data["text"]
    assert "没看到包装上的商品名称" in data["text"]

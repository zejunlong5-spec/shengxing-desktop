"""二维码解码路由（/api/vision/decode-qr）测试 — 本地 OpenCV QRCodeDetector，不调大模型。"""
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
    """造一张带白色静区的二维码 PNG（OpenCV 自带的编码器，不用额外装 qrcode 库）。"""
    import cv2
    import numpy as np

    qr = cv2.QRCodeEncoder_create().encode(text)
    size = 360
    qr = cv2.resize(qr, (size, size), interpolation=cv2.INTER_NEAREST)
    canvas = np.full((size + 80, size + 80), 255, dtype=np.uint8)   # 四周 40px 白边
    canvas[40:40 + size, 40:40 + size] = qr
    buf = io.BytesIO()
    Image.fromarray(canvas).convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _post(client, raw_b64: str):
    return client.post("/api/vision/decode-qr", json={"image": raw_b64})


def test_decode_qr_text(client):
    png = _qr_png("声行二维码测试")
    r = _post(client, "data:image/png;base64," + base64.b64encode(png).decode())
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is True
    assert data["text"] == "声行二维码测试"
    assert data["kind"] == "text"


def test_decode_qr_link(client):
    png = _qr_png("https://example.com/sx?from=qr")
    r = _post(client, base64.b64encode(png).decode())   # 不带 data: 前缀也能解
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is True
    assert data["text"] == "https://example.com/sx?from=qr"
    assert data["kind"] == "link"


def test_blank_image_not_found(client):
    buf = io.BytesIO()
    Image.new("RGB", (320, 240), "white").save(buf, format="PNG")
    r = _post(client, base64.b64encode(buf.getvalue()).decode())
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["found"] is False
    assert data["text"] == ""
    assert data["kind"] == "none"


def test_invalid_base64_rejected(client):
    r = _post(client, "这不是base64!!")
    assert r.status_code == 400


def test_read_file_falls_back_to_qr(tmp_path):
    """「念念这个文件」遇到只含二维码的图片：OCR 没文字时回退本地二维码解码。"""
    import json

    from agent import tools

    p = tmp_path / "qr_only.png"
    p.write_bytes(_qr_png("声行扫码读文件"))
    res = json.loads(tools._read_file({"path": str(p)}))
    assert res["ok"] is True
    assert "声行扫码读文件" in res["data"]["text"]
    assert "二维码内容是" in res["msg"]
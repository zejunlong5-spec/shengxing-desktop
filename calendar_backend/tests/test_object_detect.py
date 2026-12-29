"""本地离线识物（object_detect.py）单元测试。

覆盖：解码数学、方位/远近、主色命名、明暗分级、同类合并播报、模型缺失降级。
不联网、不依赖云端密钥；真实模型只用于"空白图不应检出物品"这一条冒烟。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pytest

import object_detect as od


def _png_bytes(bgr: np.ndarray) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".png", bgr)
    assert ok
    return buf.tobytes()


# ── 解码数学 ────────────────────────────────────────────────────────────
def test_decode_outputs_matches_yolox_demo_postprocess():
    """未解码输出 + 网格 → 416 像素空间的 xywh。"""
    size = 416
    raw = np.zeros((1, 3549, 85), dtype=np.float32)
    # 第 0 个格子属于 stride=8 的 (0,0)；填一个中心在格子中心、宽高 1 个 stride 的框
    raw[0, 0, :4] = [0.0, 0.0, 0.0, 0.0]
    decoded = od._decode_outputs(raw, size, od.STRIDES)
    assert decoded.shape == (3549, 85)
    # (0 + 0) * 8 = 0；exp(0) * 8 = 8
    assert decoded[0, 0] == pytest.approx(0.0)
    assert decoded[0, 1] == pytest.approx(0.0)
    assert decoded[0, 2] == pytest.approx(8.0)
    assert decoded[0, 3] == pytest.approx(8.0)


def test_decode_outputs_handles_last_stride_cell():
    """最后一个格子属于 stride=32 的 (12,12)。"""
    raw = np.zeros((1, 3549, 85), dtype=np.float32)
    raw[0, -1, :2] = [0.0, 0.0]
    decoded = od._decode_outputs(raw, 416, od.STRIDES)
    # 网格 (12,12) * stride 32
    assert decoded[-1, 0] == pytest.approx(12 * 32)
    assert decoded[-1, 1] == pytest.approx(12 * 32)


def test_label_tables_are_aligned():
    assert len(od.COCO_LABELS_EN) == 80
    assert len(od.COCO_LABELS_ZH) == 80
    # 抽查几项顺序，避免以后有人插队
    assert od.COCO_LABELS_EN[0] == "person" and od.COCO_LABELS_ZH[0] == "人"
    assert od.COCO_LABELS_EN[16] == "dog" and od.COCO_LABELS_ZH[16] == "狗"
    assert od.COCO_LABELS_EN[79] == "toothbrush" and od.COCO_LABELS_ZH[79] == "牙刷"


# ── 方位 / 远近 / 合并播报 ──────────────────────────────────────────────
def test_position_and_distance_text():
    assert od._position_text(0.1) == "左侧"
    assert od._position_text(0.5) == "正前方"
    assert od._position_text(0.9) == "右侧"
    assert od._distance_text(0.30) == "离你很近"
    assert od._distance_text(0.10) == "在前面不远处"
    assert od._distance_text(0.01) == "离得比较远"


def test_items_text_groups_same_label_with_counter():
    items = [
        {"label": "狗", "position": "正前方", "distance": "离你很近"},
        {"label": "狗", "position": "左侧", "distance": "在前面不远处"},
        {"label": "椅子", "position": "右侧", "distance": "离得比较远"},
    ]
    text = od._items_text(items)
    assert "2只狗" in text
    assert "椅子" in text
    assert text.count("狗") == 1  # 同类合并成一条


def test_items_text_single_item_has_no_counter():
    items = [{"label": "猫", "position": "正前方", "distance": "离你很近"}]
    assert od._items_text(items) == "猫（正前方，离你很近）"


# ── 明暗 / 主色 ─────────────────────────────────────────────────────────
def test_brightness_levels():
    import cv2  # noqa: F401

    dark = np.zeros((64, 64, 3), dtype=np.uint8)
    assert od.analyze_brightness(dark)["level"] == "dark"

    mid = np.full((64, 64, 3), 120, dtype=np.uint8)
    assert od.analyze_brightness(mid)["level"] == "normal"

    bright = np.full((64, 64, 3), 250, dtype=np.uint8)
    assert od.analyze_brightness(bright)["level"] == "bright"


def test_color_names_cover_basic_hues():
    assert od._color_name([0, 0, 0]) == "黑色"
    assert od._color_name([255, 255, 255]) == "白色"
    assert od._color_name([128, 128, 128]) == "灰色"
    assert od._color_name([220, 20, 20]) == "红色"
    assert od._color_name([230, 220, 30]) == "黄色"
    assert od._color_name([30, 200, 60]) == "绿色"
    assert od._color_name([30, 60, 220]) == "蓝色"


def test_dominant_color_of_solid_image():
    red = np.zeros((48, 48, 3), dtype=np.uint8)
    red[:, :, 2] = 210  # BGR → R
    info = od.dominant_color(red)
    assert info["name"] == "红色"
    assert info["rgb"][0] > 150


# ── describe_scene / 降级 ───────────────────────────────────────────────
def test_describe_scene_reports_brightness_and_color_without_model(monkeypatch):
    monkeypatch.setattr(od, "_get_session", lambda: None)
    img = np.full((120, 160, 3), 240, dtype=np.uint8)
    scene = od.describe_scene(_png_bytes(img))
    assert scene["available"] is True
    assert scene["items"] == []
    assert "没认出常见的物品" in scene["text"]
    assert scene["brightness"]["level"] == "bright"
    assert scene["color"]["name"] == "白色"


def test_describe_scene_on_undecodable_bytes_is_unavailable():
    scene = od.describe_scene(b"this-is-not-an-image")
    assert scene["available"] is False
    assert scene["text"] == ""
    assert scene["items"] == []


def test_detect_returns_empty_when_model_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(od, "MODEL_PATH", tmp_path / "nope.onnx")
    monkeypatch.setattr(od, "_session", None)
    monkeypatch.setattr(od, "_unavailable_reason", None)
    assert od.model_available() is False
    assert od.detect(_png_bytes(np.zeros((32, 32, 3), dtype=np.uint8))) == []


@pytest.mark.skipif(not od.model_available(), reason="本地识物模型不在位")
def test_real_model_finds_nothing_on_blank_image():
    """真实模型冒烟：纯色图不应凭空检出物品。"""
    blank = np.full((240, 320, 3), 255, dtype=np.uint8)
    assert od.detect(_png_bytes(blank)) == []

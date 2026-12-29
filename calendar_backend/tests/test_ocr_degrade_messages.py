"""屏幕找字 / 读图片的降级文案必须分清「组件没装好」和「这次出错」（2026-12-29）

背景：原来 _find_on_screen 把「视觉模块 import 失败」「OCR 组件缺失」「OCR 抛异常」
混成一句「屏幕文字识别出错了，稍后再试」。缺依赖的机器上用户会一直重试、永远等不到，
巡检脚本也因此报假警报（它用没有 rapidocr 的系统 Python 跑）。
"""

import json

import PIL.ImageGrab as IG
from PIL import Image

import agent.tools as T
import routes.vision as V


def _fake_screen(monkeypatch):
    monkeypatch.setattr(IG, "grab", lambda: Image.new("RGB", (200, 120), "white"))


def test_find_on_screen_reports_missing_dependency(monkeypatch):
    _fake_screen(monkeypatch)
    monkeypatch.setattr(V, "_get_ocr", lambda: None)
    monkeypatch.setattr(V, "_ocr_error", "ImportError: No module named 'rapidocr_onnxruntime'")

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is False
    assert "没装好" in d["msg"]
    assert "重新安装" in d["msg"]
    assert "稍后再试" not in d["msg"], "缺依赖不能再说「稍后再试」，用户会一直白等"
    assert "rapidocr_onnxruntime" in d["msg"], "必须带上真实原因，方便排查"


def test_find_on_screen_reports_runtime_error(monkeypatch):
    _fake_screen(monkeypatch)

    def _boom(_arr):
        raise RuntimeError("onnx 推理炸了")

    monkeypatch.setattr(V, "_get_ocr", lambda: _boom)

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is False
    assert "稍后再试" in d["msg"]
    assert "没装好" not in d["msg"]
    assert "onnx 推理炸了" in d["msg"]


def test_find_on_screen_reports_module_import_failure(monkeypatch):
    _fake_screen(monkeypatch)
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "routes.vision":
            raise ImportError("视觉模块坏了")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is False
    assert "没加载上" in d["msg"]
    assert "重新安装" in d["msg"]


def test_read_file_image_reports_missing_dependency(monkeypatch, tmp_path):
    p = tmp_path / "图.png"
    Image.new("RGB", (40, 40), "white").save(p)
    monkeypatch.setattr(V, "_get_ocr", lambda: None)
    monkeypatch.setattr(V, "_ocr_error", "ImportError: No module named 'rapidocr_onnxruntime'")

    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is False
    assert "没装好" in d["msg"]
    assert "稍后再试" not in d["msg"]


def test_read_file_image_reports_broken_file(monkeypatch, tmp_path):
    p = tmp_path / "坏图.png"
    p.write_bytes("这不是一张真图片".encode("utf-8"))
    monkeypatch.setattr(V, "_get_ocr", lambda: (lambda arr: ([], None)))

    d = json.loads(T._read_file({"path": str(p)}, ""))
    assert d["ok"] is False
    assert "打不开" in d["msg"]


def test_ocr_missing_reason_helper(monkeypatch):
    monkeypatch.setattr(V, "_get_ocr", lambda: None)
    monkeypatch.setattr(V, "_ocr_error", None)
    assert V.ocr_missing_reason() == "RapidOCR 未安装"

    monkeypatch.setattr(V, "_get_ocr", lambda: object())
    assert V.ocr_missing_reason() is None

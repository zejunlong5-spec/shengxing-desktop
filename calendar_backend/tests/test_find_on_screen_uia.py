"""find_on_screen：控件树优先 + 截屏 OCR 兜底（2026-12-29 接入）

为什么要改：原来只有截屏 OCR 一条路，OCR 会把「确定」认成「确走」，也不知道
那是个按钮；现在先读 UIAutomation 控件树（pywinauto，纯只读），命中就直接说
「『确定』按钮在屏幕下方偏右」，没命中再回退截屏认字。

这些测试全部用假的控件树和假的 OCR，不碰真实屏幕、不点任何东西。
"""

import json

import pytest

import agent.tools as T

# 单测不碰真实屏幕：把「物理屏幕尺寸」固定成 1920x1080（原点在左上角）
W, H = 1920, 1080
_REAL_SCREEN_SIZE = T._physical_screen_size


@pytest.fixture(autouse=True)
def _fixed_screen(monkeypatch):
    monkeypatch.setattr(T, "_physical_screen_size", lambda: (W, H, 0, 0))


def _rect(fx: float, fy: float, w: int = 80, h: int = 30):
    """按屏幕比例造一个矩形，中心落在 (fx*W, fy*H)。"""
    cx, cy = fx * W, fy * H
    return [int(cx - w / 2), int(cy - h / 2), int(cx + w / 2), int(cy + h / 2)]


def _ctrl(name, ctype="Button", rect=None, depth=1):
    return {"id": 1, "type": ctype, "name": name, "automation_id": "", "depth": depth,
            "rect": rect}


def _patch_tree(monkeypatch, result, calls=None):
    import agent.control_tree as CT

    def fake(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(CT, "list_active_window_controls", fake)


def _patch_ocr(monkeypatch, items):
    """假 OCR：items 是 [(text, fx, fy)]；传 None 表示组件没装好。"""
    import routes.vision as V
    from PIL import Image

    monkeypatch.setattr("PIL.ImageGrab.grab", lambda *a, **k: Image.new("RGB", (W, H), "white"))

    if items is None:
        monkeypatch.setattr(V, "_get_ocr", lambda: None)
        monkeypatch.setattr(V, "ocr_missing_reason", lambda: "测试环境故意不装")
        return

    def fake_ocr(arr):
        out = []
        for text, fx, fy in items:
            x, y = fx * W, fy * H
            out.append([[[x - 40, y - 15], [x + 40, y - 15], [x + 40, y + 15], [x - 40, y + 15]],
                        text, 0.99])
        return out, None

    monkeypatch.setattr(V, "_get_ocr", lambda: fake_ocr)


def _no_screenshot(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("控件树已经命中，不应该再截屏")

    monkeypatch.setattr("PIL.ImageGrab.grab", boom)


# ── 控件树命中 ────────────────────────────────────────────────────────────
def test_control_tree_hit_skips_screenshot(monkeypatch):
    _patch_tree(monkeypatch, {
        "ok": True, "fallback": False, "window_title": "微信", "error": None,
        "controls": [_ctrl("聊天记录"), _ctrl("确定", "Button", _rect(0.9, 0.9))],
    })
    _no_screenshot(monkeypatch)

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert d["data"]["source"] == "control_tree"
    assert d["data"]["matches"] == 1
    assert d["data"]["window_title"] == "微信"
    assert "确定" in d["msg"]
    assert "按钮" in d["msg"]          # 说清是什么控件
    assert "下方偏右" in d["msg"]      # 方位按屏幕比例算
    assert "微信" in d["msg"]


def test_control_tree_says_position_and_type(monkeypatch):
    _patch_tree(monkeypatch, {
        "ok": True, "fallback": False, "window_title": "记事本", "error": None,
        "controls": [_ctrl("搜索", "Edit", _rect(0.1, 0.1)),
                     _ctrl("搜索一下", "Button", _rect(0.5, 0.5))],
    })
    _no_screenshot(monkeypatch)
    d = json.loads(T._find_on_screen({"keyword": "搜索"}, ""))
    assert d["ok"] is True
    assert d["data"]["matches"] == 2
    assert "输入框" in d["msg"]
    assert "上方偏左" in d["msg"]
    assert "中间" in d["msg"]


def test_control_tree_orders_top_to_bottom_and_caps_three(monkeypatch):
    controls = [_ctrl("确定", "Button", _rect(0.5, 0.9)),
                _ctrl("确定", "Button", _rect(0.5, 0.1)),
                _ctrl("确定", "Button", _rect(0.5, 0.5)),
                _ctrl("确定", "Button", _rect(0.5, 0.7))]
    _patch_tree(monkeypatch, {"ok": True, "fallback": False, "window_title": "",
                              "error": None, "controls": controls})
    _no_screenshot(monkeypatch)
    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert d["data"]["matches"] == 4
    assert len(d["data"]["positions"]) == 3
    assert "另外还有 1 处" in d["msg"]
    # 第一条必须是最上面那个
    assert "上方" in d["data"]["positions"][0]


def test_control_tree_asks_for_rect(monkeypatch):
    calls = []
    _patch_tree(monkeypatch, {"ok": True, "fallback": False, "window_title": "",
                              "error": None, "controls": []}, calls=calls)
    _patch_ocr(monkeypatch, [])
    T._find_on_screen({"keyword": "确定"}, "")
    assert calls, "应该调用了控件树扫描"
    assert calls[0].get("with_rect") is True
    assert calls[0].get("timeout_ms") == 1500


# ── 没命中 / 不可用 → 回退 OCR ───────────────────────────────────────────
def test_no_hit_falls_back_to_ocr(monkeypatch):
    _patch_tree(monkeypatch, {"ok": True, "fallback": False, "window_title": "画图",
                              "error": None,
                              "controls": [_ctrl("文件"), _ctrl("另存为")]})
    _patch_ocr(monkeypatch, [("确定", 0.2, 0.8)])

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert d["data"]["source"] == "ocr"
    assert "确定" in d["msg"]


def test_tree_unavailable_falls_back_to_ocr(monkeypatch):
    _patch_tree(monkeypatch, RuntimeError("UIA 崩了"))
    _patch_ocr(monkeypatch, [("确定", 0.5, 0.5)])

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert d["data"]["source"] == "ocr"


def test_tree_not_ok_falls_back_to_ocr(monkeypatch):
    _patch_tree(monkeypatch, {"ok": False, "fallback": True, "window_title": "",
                              "error": "pywinauto 未安装", "controls": []})
    _patch_ocr(monkeypatch, [("确定", 0.5, 0.5)])
    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert d["data"]["source"] == "ocr"


def test_zero_area_and_rectless_controls_are_ignored(monkeypatch):
    _patch_tree(monkeypatch, {
        "ok": True, "fallback": False, "window_title": "", "error": None,
        "controls": [_ctrl("确定", "Button", None),
                     _ctrl("确定", "Button", [100, 100, 100, 100])],  # 面积为 0
    })
    _patch_ocr(monkeypatch, [])
    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is False
    assert "窗口控件和截屏认字都看过了" in d["msg"]


def test_ocr_missing_says_both_paths_checked(monkeypatch):
    _patch_tree(monkeypatch, {"ok": True, "fallback": False, "window_title": "",
                              "error": None, "controls": [_ctrl("文件")]})
    _patch_ocr(monkeypatch, None)
    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is False
    assert "没装好" in d["msg"]
    assert "窗口控件里也没找到「确定」" in d["msg"]


def test_keyword_required():
    d = json.loads(T._find_on_screen({}, ""))
    assert d["ok"] is False
    assert "找什么字" in d["msg"]


def test_uses_physical_reference_not_logical_metrics(monkeypatch):
    """150% 缩放的机器上，逻辑像素会把屏幕正中间算成「下方偏右」——必须用物理坐标。"""
    monkeypatch.setattr(T, "_physical_screen_size", lambda: (2560, 1600, 0, 0))
    _patch_tree(monkeypatch, {
        "ok": True, "fallback": False, "window_title": "", "error": None,
        "controls": [_ctrl("确定", "Button", [1200, 750, 1360, 850])],
    })
    _no_screenshot(monkeypatch)

    d = json.loads(T._find_on_screen({"keyword": "确定"}, ""))
    assert d["ok"] is True
    assert "中间" in d["msg"]
    assert "偏右" not in d["msg"] and "下方" not in d["msg"]


def test_physical_screen_size_is_sane_on_this_machine():
    """真机只读：UIA 桌面矩形必须和控件坐标同一套坐标系（150% 缩放时不能是逻辑像素）。"""
    try:
        w, h, ox, oy = _REAL_SCREEN_SIZE()
    except Exception as e:  # 没有桌面会话（服务/无头）时跳过
        pytest.skip(f"拿不到屏幕尺寸: {e}")
    assert w > 100 and h > 100
    assert abs(ox) < 10000 and abs(oy) < 10000

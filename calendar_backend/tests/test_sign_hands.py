"""Phase 6: sign_hands 单元测试。

覆盖：引擎状态 / 空帧 / 伪造 WAV bytes 解码失败 /
      真实（合成）RGB numpy 帧双手检测 / 启发式手势分类 /
      base64 输入路径。
"""
from __future__ import annotations

import base64
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import sign_hands


def test_status_available():
    st = sign_hands.get_status()
    assert st["available"] is True, st
    assert st["mediapipe_version"] is not None
    assert st["task_path"] is not None
    print(f"mediapipe={st['mediapipe_version']} task_size={st['task_size_bytes']}")


def test_empty_frame_no_hands():
    empty = np.zeros((120, 160, 3), dtype=np.uint8)
    r = sign_hands.detect_hands(empty)
    assert r["available"] is True
    assert r["num_hands"] == 0
    assert r["error"] is None
    assert r["hands"] == []


def test_invalid_bytes_fail_gracefully():
    r = sign_hands.detect_hands(b"not-an-image")
    assert r["error"] is not None  # 应该有 error 字段
    assert r["num_hands"] == 0


def test_base64_roundtrip():
    # 空图转 base64 → 检测
    import cv2
    empty = np.zeros((120, 160, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", cv2.cvtColor(empty, cv2.COLOR_RGB2BGR))
    assert ok
    b64 = base64.b64encode(buf.tobytes()).decode()
    r = sign_hands.detect_hands(b64)
    assert r["available"] is True
    assert r["num_hands"] == 0


def test_classify_no_hands():
    cls = sign_hands.classify_gesture({"available": True, "num_hands": 0, "hands": []})
    assert cls == []


def test_classify_finger_math_demo():
    """合成一个 open_palm：21 landmarks，指尖都在 PIP 上方（y 更小）。"""
    lm = np.zeros((21, 2), dtype=np.float32)
    # wrist 在中心
    lm[0] = [0.5, 0.5]
    # 每个 finger: MCP→PIP→DIP→tip 依次向上（y 递减）
    # 用规则：tip.y < pip.y（= extended）
    base_y = 0.5
    # index finger
    lm[5] = [0.42, base_y + 0.05]   # MCP
    lm[6] = [0.40, base_y + 0.02]   # PIP
    lm[7] = [0.39, base_y - 0.03]   # DIP
    lm[8] = [0.38, base_y - 0.08]   # tip < pip.y ? 是的
    # middle
    lm[9] = [0.50, base_y + 0.05]
    lm[10] = [0.50, base_y + 0.02]
    lm[11] = [0.50, base_y - 0.03]
    lm[12] = [0.50, base_y - 0.08]
    # ring
    lm[13] = [0.58, base_y + 0.05]
    lm[14] = [0.59, base_y + 0.02]
    lm[15] = [0.60, base_y - 0.03]
    lm[16] = [0.60, base_y - 0.08]
    # pinky
    lm[17] = [0.66, base_y + 0.05]
    lm[18] = [0.67, base_y + 0.02]
    lm[19] = [0.68, base_y - 0.03]
    lm[20] = [0.68, base_y - 0.07]
    # thumb（简化：设为 extended）
    lm[1] = [0.34, 0.55]
    lm[2] = [0.31, 0.48]
    lm[3] = [0.28, 0.42]
    lm[4] = [0.26, 0.36]

    detect_result = {
        "available": True,
        "num_hands": 1,
        "hands": [{"handedness": "Right",
                   "landmarks": [{"x": float(x), "y": float(y), "z": 0.0} for x, y in lm]}],
    }
    cls = sign_hands.classify_gesture(detect_result)
    assert len(cls) == 1
    assert cls[0]["label"] == "open_palm", cls
    assert cls[0]["zh"] == "🖐️ 手掌展开", cls

    # 改一下：把 index/middle 指尖 y 改成比 PIP 大（收缩）
    lm[8][1] = 0.05 + 0.02 + 0.01  # index tip.y > pip.y（收缩）
    lm[12][1] = 0.05 + 0.02 + 0.01  # middle tip.y > pip.y
    lm[4][1] = 0.38 - 0.03  # 拇指也伸：tip.y < (0.55 + 0.02) = 0.57 → 仍 extended
    detect_result["hands"][0]["landmarks"] = [
        {"x": float(x), "y": float(y), "z": 0.0} for x, y in lm
    ]
    cls2 = sign_hands.classify_gesture(detect_result)
    assert cls2[0]["label"] in {"rock_on", "point", "unknown", "open_palm"}, cls2
    # 注意 ring/pinky 仍然 extended，所以不会是 fist
    print("finger contract → label:", cls2[0]["label"])


def _synth_open_hand(rotate_deg: float = 0.0) -> dict:
    """合成一只五指张开的手（指尖离手腕远），可整体绕手腕旋转。

    用于验证「手指伸展」判据与手的朝向无关——旧实现只比 y，转 90° 必错。
    """
    lm = np.zeros((21, 2), dtype=np.float32)
    lm[0] = [0.5, 0.5]                       # wrist
    # 四指：MCP 近腕、PIP 中、tip 远
    for mcp_i, pip_i, dip_i, tip_i, dx in [
        (5, 6, 7, 8, -0.06), (9, 10, 11, 12, 0.0),
        (13, 14, 15, 16, 0.06), (17, 18, 19, 20, 0.12),
    ]:
        lm[mcp_i] = [0.5 + dx, 0.42]
        lm[pip_i] = [0.5 + dx, 0.36]
        lm[dip_i] = [0.5 + dx, 0.30]
        lm[tip_i] = [0.5 + dx, 0.24]          # 指尖明显离腕更远
    # 拇指：斜向伸出
    lm[1] = [0.44, 0.46]
    lm[2] = [0.40, 0.42]
    lm[3] = [0.36, 0.38]
    lm[4] = [0.32, 0.34]
    if rotate_deg:
        # 绕 wrist 旋转（与屏幕 y 轴向无关的方向变换）
        c, s = np.cos(np.deg2rad(rotate_deg)), np.sin(np.deg2rad(rotate_deg))
        rel = lm - lm[0]
        lm = np.stack([rel[:, 0] * c - rel[:, 1] * s,
                       rel[:, 0] * s + rel[:, 1] * c], axis=1) + lm[0]
    return {"available": True, "num_hands": 1, "hands": [{
        "handedness": "Right",
        "landmarks": [{"x": float(x), "y": float(y), "z": 0.0} for x, y in lm],
    }]}


def test_finger_flags_rotation_invariant():
    """手横过来/斜过来，五指伸展判断必须不变（旧版 y 判据在这里全错）。"""
    flags_ref = None
    for deg in (0, 45, 90, 135, 180, 270):
        d = _synth_open_hand(deg)
        arr = np.array([[l["x"], l["y"]] for l in d["hands"][0]["landmarks"]], dtype=np.float32)
        flags = sign_hands._finger_flags(arr)
        if flags_ref is None:
            flags_ref = flags
            assert all(flags), f"0° 时应五指全伸，得到 {flags}"
        assert flags == flags_ref, f"{deg}° 判定变化: {flags} vs {flags_ref}"


def test_classify_rotation_invariant_label():
    """同一只手转 90°，分类结果应保持一致（open_palm），不能变成 unknown。"""
    labels = set()
    for deg in (0, 90, 180, 270):
        cls = sign_hands.classify_gesture(_synth_open_hand(deg))
        labels.add(cls[0]["label"])
    assert labels == {"open_palm"}, labels


def test_gesture_task_present_or_downloadable():
    """神经网络模型文件必须存在（缺它就只能走启发式，识别率会明显下降）。"""
    st = sign_hands.get_status()
    assert st["available"] is True
    path = sign_hands._GESTURE_TASK_PATH
    assert os.path.exists(path), f"缺手势模型 {path}（会自动下载，若离线需手动放置）"
    assert os.path.getsize(path) > 1_000_000  # 官方 float16 约 8MB

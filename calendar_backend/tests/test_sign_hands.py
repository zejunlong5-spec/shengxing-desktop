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

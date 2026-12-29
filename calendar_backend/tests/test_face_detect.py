"""表情识别（sign_face.py）回归测试。

背景：2026-12-29 用户反馈「表情识别不生效、不能真的识别」，查出三处叠加：
  1. mediapipe 0.10.35 里 mp.Image 没有 ImageFormat 属性（应为 mp.ImageFormat），
     每次 /api/face/detect 直接 AttributeError → HTTP 500，前端 catch{} 静默吞掉；
  2. FaceLandmarkerOptions 默认 output_face_blendshapes=False，52 个表情系数永远为空；
  3. classify_expression 读的是 smileLeft/smileRight，而官方键名是 mouthSmileLeft/mouthSmileRight，
     微笑永远判成中性。
本文件锁住这三处不再回归（阈值取自真实人脸照片实测值）。
"""
from __future__ import annotations

import base64
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cv2

import sign_face


def test_classify_uses_official_blendshape_names():
    # 微笑（真实照片实测 mouthSmileLeft 0.85 / Right 0.84；旧代码写 smileLeft 取不到 → neutral）
    assert sign_face.classify_expression({"mouthSmileLeft": 0.85, "mouthSmileRight": 0.84}) == "smile"
    # 惊讶（实测 browInnerUp 0.75 / browOuterUpLeft 0.87 / jawOpen 0.90）
    assert sign_face.classify_expression({
        "browInnerUp": 0.75, "browOuterUpLeft": 0.87, "browOuterUpRight": 0.69, "jawOpen": 0.90,
    }) == "surprise"
    # 皱眉（实测 browDownLeft 0.68 / Right 0.70）
    assert sign_face.classify_expression({"browDownLeft": 0.68, "browDownRight": 0.70}) == "frown"
    # 只是张嘴（实测 jawOpen 0.54，眉毛没抬）
    assert sign_face.classify_expression({"jawOpen": 0.54}) == "mouth_open"
    # 眨眼
    assert sign_face.classify_expression({"eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.85}) == "blink"
    # 中性证件照实测值不能被误判成皱眉/惊讶
    assert sign_face.classify_expression({
        "browDownLeft": 0.38, "browDownRight": 0.43,
        "browInnerUp": 0.31, "browOuterUpLeft": 0.36, "browOuterUpRight": 0.24,
    }) == "neutral"
    assert sign_face.classify_expression({}) == "neutral"


def test_face_status_available():
    st = sign_face.face_status()
    assert st["available"] is True, st
    assert st["error"] is None
    assert st["task_exists"] is True
    assert st["expressions"] == ["smile", "frown", "surprise", "blink", "mouth_open", "neutral"]


def test_detect_faces_blank_frame_does_not_raise():
    """旧版在 mediapipe 0.10.35 下这里会抛 AttributeError → /api/face/detect 500。"""
    empty = np.zeros((120, 160, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", empty)
    assert ok
    b64 = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
    r = sign_face.detect_faces(b64)
    assert r["available"] is True
    assert r["error"] is None
    assert r["num_faces"] == 0
    assert r["faces"] == []


def test_detect_faces_invalid_base64():
    r = sign_face.detect_faces("not-base64!!")
    assert r["num_faces"] == 0
    assert r["error"] is not None


def test_face_route_returns_faces_key():
    from routes.face import face_detect, FaceDetectReq

    empty = np.zeros((64, 64, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", empty)
    assert ok
    b64 = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
    out = face_detect(FaceDetectReq(image=b64))
    assert out["available"] is True
    assert out["error"] is None
    assert isinstance(out["faces"], list)
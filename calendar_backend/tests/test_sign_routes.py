"""routes/sign.py 序列累计测试 — 双手帧只推主手，静态手势全部返回。

背景：序列模型用单手数据训练（30 帧×63 维）。旧代码把两只手的帧交替 push
进同一个缓冲，左右手关键点混进同一段序列，推理必乱。现在只推 hands[0]。
"""
from __future__ import annotations

import base64
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.sign as sign_routes
import sign_sequence as sq


def _fake_hand(idx):
    return {
        "hand_index": idx,
        "handedness": "Right" if idx == 0 else "Left",
        "landmarks": [{"x": 0.5 + idx * 0.1, "y": 0.5, "z": 0.0} for _ in range(21)],
    }


@pytest.fixture()
def client(monkeypatch):
    def fake_detect(frame_input, max_num_hands=2):
        return {"available": True, "mediapipe_version": "test",
                "image_shape": {"h": 120, "w": 160},
                "num_hands": 2, "hands": [_fake_hand(0), _fake_hand(1)], "error": None}

    def fake_classify(result, frame_input=None):
        return [
            {"handedness": "Right", "label": "Thumb_Up", "zh": "👍 点赞",
             "confidence": 0.8, "agent_prompt": None, "method": "mediapipe_gesture_recognizer"},
            {"handedness": "Left", "label": "Victory", "zh": "✌️ 剪刀",
             "confidence": 0.7, "agent_prompt": None, "method": "mediapipe_gesture_recognizer"},
        ]

    monkeypatch.setattr(sign_routes, "detect_hands", fake_detect)
    monkeypatch.setattr(sign_routes, "classify_gesture", fake_classify)
    sq.get_sequence_buffer().reset()
    app = FastAPI()
    app.include_router(sign_routes.router)
    yield TestClient(app)
    sq.get_sequence_buffer().reset()


def test_two_hands_push_only_primary(client):
    buf = sq.get_sequence_buffer()
    payload = {"frame_base64": base64.b64encode(b"\x00").decode()}
    r1 = client.post("/api/sign/detect", json=payload)
    assert r1.status_code == 200
    data = r1.json()["data"]
    # 双手静态手势都返回给前端
    assert len(data["gestures"]) == 2
    # 但序列缓冲每帧只 +1（不是 +2）
    assert buf.get_state()["frames"] == 1
    client.post("/api/sign/detect", json=payload)
    assert buf.get_state()["frames"] == 2


def test_no_accumulate_flag(client):
    buf = sq.get_sequence_buffer()
    payload = {"frame_base64": base64.b64encode(b"\x00").decode(),
               "accumulate_sequence": False}
    r = client.post("/api/sign/detect", json=payload)
    assert r.status_code == 200
    assert buf.get_state()["frames"] == 0
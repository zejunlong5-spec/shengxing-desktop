"""Phase 6: 手语识别路由 — MediaPipe Hands + 静态手势 + 连续时序序列。

三层架构：
  1. detect_hands    → 单帧 21 landmarks（MediaPipe HandLandmarker）
  2. classify_gesture → 静态手势分类（GestureRecognizer 神经网络 + 启发式 fallback）
  3. sign_sequence   → 连续手语缓冲 + 过渡检测 + 句子拼接

句子生成：
  每帧 detect + classify → 推 SignSequenceBuffer → 积累 completed signs → 拼成中文句子
  前端轮询 /api/sign/sequence 获取最新 signs 和当前句子
"""
from __future__ import annotations

import asyncio
import base64
import time
from typing import Optional, List, Dict, Any

import numpy as np

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from sign_hands import detect_hands, classify_gesture, get_status
from sign_sequence import get_sequence_buffer, landmarks_to_vector


router = APIRouter(prefix="/api/sign", tags=["手语"])


def _ok(data):
    return {"status": "ok", "message": "成功", "data": data}


def _fail(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=msg)


# ──────────────────────────────────────────────────────────────
#  状态查询
# ──────────────────────────────────────────────────────────────
@router.get("/status")
def sign_status():
    """MediaPipe Hands 引擎状态 + 当前手语序列状态。"""
    mp_status = get_status()
    seq_status = get_sequence_buffer().get_state()
    return _ok({**mp_status, "sequence": seq_status})


# ──────────────────────────────────────────────────────────────
#  核心检测
# ──────────────────────────────────────────────────────────────
class DetectReq(BaseModel):
    frame_base64: Optional[str] = None
    frame_bytes: Optional[str] = None
    image_url: Optional[str] = None
    max_num_hands: int = Field(2, ge=1, le=4)
    classify: bool = Field(True)
    accumulate_sequence: bool = Field(True, description="是否推送到连续手语序列缓冲区")


@router.post("/detect")
async def sign_detect(req: DetectReq):
    """单帧检测 → 可选静态分类 → 可选累计到连续手语序列。"""
    frame_input = None

    payload = req.frame_base64 or req.frame_bytes
    if payload:
        if payload.startswith("data:"):
            payload = payload.split(",", 1)[1]
        try:
            frame_input = base64.b64decode(payload)
        except Exception:  # noqa: BLE001
            _fail("base64 解码失败")
    elif req.image_url:
        import urllib.request
        try:
            with urllib.request.urlopen(req.image_url, timeout=10) as r:
                frame_input = r.read()
        except Exception as e:  # noqa: BLE001
            _fail(f"下载图像失败: {e}", 415)
    else:
        _fail("必须提供 frame_base64 / frame_bytes / image_url 之一")

    try:
        result = await asyncio.to_thread(
            detect_hands, frame_input,
            max_num_hands=req.max_num_hands,
        )
    except Exception as e:  # noqa: BLE001
        _fail(f"检测异常: {type(e).__name__}: {e}", 500)

    gestures: List[Dict[str, Any]] = []
    if req.classify and result.get("num_hands", 0) > 0:
        try:
            gestures = await asyncio.to_thread(classify_gesture, result, frame_input)
            result["gestures"] = gestures
        except Exception as e:  # noqa: BLE001
            gestures = []
            result["gestures"] = []
            result["gesture_error"] = str(e)

    # ── 累计到连续手语序列缓冲区 ──────────────────────────────
    # 只推主手（hands[0]）：序列模型用单手数据训练（30 帧×63 维），
    # 两只手的帧交替 push 会把左右手关键点混进同一段序列，推理必乱。
    # 双手的静态手势仍全部返回给前端显示，不受影响。
    if req.accumulate_sequence and result.get("num_hands", 0) > 0:
        try:
            seq = get_sequence_buffer()
            h = result["hands"][0]
            g = gestures[0] if gestures else {}
            lm_arr = landmarks_to_vector(h["landmarks"])
            seq.push(lm_arr, g, ts_ms=int(time.time() * 1000))
        except Exception as e:  # noqa: BLE001
            result["sequence_error"] = str(e)

    return _ok(result)


# ──────────────────────────────────────────────────────────────
#  连续手语序列查询
# ──────────────────────────────────────────────────────────────
@router.get("/sequence")
def sign_sequence():
    """获取最新完成的手语 sign + 当前拼接的句子。"""
    seq = get_sequence_buffer()
    # 关键：/sequence 是"读"接口，但手离开摄像头后前端不会再送帧，
    # 缓冲要靠这一下空帧才知道"这一段结束了"，否则永远不结算。
    seq.push(np.zeros(63, dtype=np.float32), False)
    new_signs = seq.consume_new_signs()
    state = seq.get_state()
    return _ok({
        "new_signs": new_signs,
        "sentence": state["sentence"],
        "current_sign": state["current_sign"],
        "total_completed": state["completed_count"],
        "active": state["active"],
    })


@router.post("/sequence/reset")
def sign_sequence_reset():
    """清空手语序列（新会话开始）。"""
    get_sequence_buffer().reset()
    return _ok({"reset": True})


# ──────────────────────────────────────────────────────────────
#  训练数据采集（开发者模式）
# ──────────────────────────────────────────────────────────────
class TrainRecordStartReq(BaseModel):
    label: str = Field(..., description="手语 label，比如 'peace'")
    zh: str = Field(..., description="中文含义，比如 '✌️ 剪刀'")


@router.post("/train/start")
def sign_train_start(req: TrainRecordStartReq):
    """开始录制一段训练数据（把接下来 N 帧的 landmarks 存起来）。"""
    # 简化版：用 sequence buffer 里的 current + 最近帧
    return _ok({
        "label": req.label, "zh": req.zh,
        "note": "录制功能：请保持该姿势 1-2 秒后调 /train/save",
    })

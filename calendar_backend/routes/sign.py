"""Phase 6: 手语识别路由 — MediaPipe Hands 关键点 + 静态手势分类。"""
from __future__ import annotations

import asyncio
import base64
import json
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from sign_hands import detect_hands, classify_gesture, get_status


router = APIRouter(prefix="/api/sign", tags=["手语"])


def _ok(data):
    return {"status": "ok", "message": "成功", "data": data}


def _fail(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=msg)


@router.get("/status")
def sign_status():
    """查询 MediaPipe Hands 引擎状态（是否可用 / mediapipe 版本 / task 文件）。"""
    return _ok(get_status())


class DetectReq(BaseModel):
    """detect 请求体：base64 JPEG/PNG 帧，或直接 JPEG/PNG bytes 也可（multipart）。"""
    frame_base64: Optional[str] = Field(None, description="base64 编码的 JPEG/PNG 图像（data URI 前缀可带可不带）")
    frame_bytes: Optional[str] = Field(None, description="已由前端预先编码的原始图像 bytes 的 base64（同 frame_base64）")
    image_url: Optional[str] = Field(None, description="可访问的图像 URL（后端下载）")
    max_num_hands: int = Field(2, ge=1, le=4)
    min_detection_confidence: float = Field(0.4, ge=0.1, le=1.0)
    classify: bool = Field(True, description="是否同时跑静态手势分类")


@router.post("/detect")
async def sign_detect(req: DetectReq):
    """核心检测：frame → 双手 21 × 2 关键点 + 可选静态手势分类。"""
    frame_input = None

    # 三种输入方式
    payload = req.frame_base64 or req.frame_bytes
    if payload:
        # 去掉 data URI 前缀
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

    # detect 是 CPU-bound 函数，丢到线程池
    try:
        result = await asyncio.to_thread(
            detect_hands, frame_input,
            max_num_hands=req.max_num_hands,
            min_detection_confidence=req.min_detection_confidence,
        )
    except Exception as e:  # noqa: BLE001
        _fail(f"检测异常: {type(e).__name__}: {e}", 500)

    if req.classify and result.get("num_hands", 0) > 0:
        try:
            gesture = await asyncio.to_thread(classify_gesture, result)
            result["gestures"] = gesture
        except Exception as e:  # noqa: BLE001
            result["gestures"] = []
            result["gesture_error"] = str(e)

    return _ok(result)


class GestureReq(BaseModel):
    """直接对已有的 detect result 做分类（前端缓存帧，只跑一次 detect）。"""
    detect_result: dict


@router.post("/classify")
async def sign_classify(req: GestureReq):
    return _ok(await asyncio.to_thread(classify_gesture, req.detect_result))

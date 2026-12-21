"""Phase 7: /api/face/* — 人脸/表情识别路由。"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/face", tags=["face"])


class FaceDetectReq(BaseModel):
    image: str  # base64 JPEG


@router.get("/status")
def face_status():
    from sign_face import face_status
    return face_status()


@router.post("/detect")
def face_detect(req: FaceDetectReq):
    from sign_face import detect_faces
    return detect_faces(req.image)

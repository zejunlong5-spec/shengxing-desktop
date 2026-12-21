"""Phase 7: /api/tts/* — 本地 MeloTTS 语音合成路由。"""
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/tts", tags=["tts"])


class TtsReq(BaseModel):
    text: str
    voice: str = "zh-CN-XiaoxiaoNeural"
    rate: str = "+0%"
    volume: str = "+0%"


@router.get("/status")
def tts_status():
    from sign_tts import tts_status
    return tts_status()


@router.post("/synthesize")
def tts_synthesize(req: TtsReq):
    from sign_tts import synthesize
    wav = synthesize(req.text, voice=req.voice, rate=req.rate, volume=req.volume)
    if wav is None:
        raise HTTPException(status_code=500, detail="TTS 合成失败（可能模型未加载）")
    return Response(content=wav, media_type="audio/wav",
                    headers={"Content-Disposition": "inline; filename=tts.wav"})

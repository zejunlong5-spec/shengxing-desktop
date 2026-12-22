"""LLM 供应商/模型运行时状态查询与切换（不重启后端即时生效，重启后恢复 .env 默认）。"""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from loguru import logger

from agent.llm import (
    get_status_provider,
    get_runtime_provider,
    set_runtime_provider,
    set_runtime_model,
    list_available_providers,
    list_provider_models,
    provider_has_api_key,
    _PROVIDERS,
)

router = APIRouter(prefix="/api/llm", tags=["llm"])


class SwitchReq(BaseModel):
    provider: str
    model: Optional[str] = None  # 供应商下的具体模型；不传回落该供应商 .env 默认


def _info() -> dict:
    prov = get_status_provider()
    return {
        "current": prov.name,
        "model": prov.model,
        "runtime_override": get_runtime_provider(),
        "available": list_available_providers(),
        "providers": [
            {
                "name": name,
                "configured": provider_has_api_key(name),
                "models": list_provider_models(name),
            }
            for name in _PROVIDERS
        ],
        "current_configured": provider_has_api_key(prov.name),
    }


@router.get("/status")
async def llm_status():
    return {"status": "ok", "data": _info()}


@router.post("/switch")
async def llm_switch(req: SwitchReq):
    name = (req.provider or "").strip().lower()
    available = list_available_providers()
    if name not in available:
        raise HTTPException(
            status_code=400,
            detail=f"供应商 {name!r} 不可用或未配置 API Key，可选: {available}",
        )
    try:
        set_runtime_provider(name)
        # 先设供应商再设模型：model=None 时清除该供应商的模型覆盖，回落 .env 默认
        set_runtime_model(name, req.model)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    info = _info()
    logger.info(f"LLM 切换为 {info['current']} (model={info['model']})")
    return {"status": "ok", "data": info}

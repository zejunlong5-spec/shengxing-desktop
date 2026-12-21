"""Phase 7: /api/memory/* — 记忆向量搜索路由。"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Tuple, Optional

router = APIRouter(prefix="/api/memory", tags=["memory"])


class MemorySearchReq(BaseModel):
    query: str
    top_k: int = 5


class MemoryAddReq(BaseModel):
    text: str
    memory_id: int = -1


@router.get("/status")
def memory_status():
    from memory_embed import memory_embed_status
    DB = r"D:\timeplay\TimePlay\calendar_backend\calendar.db"
    return memory_embed_status(DB)


@router.post("/add")
def memory_add(req: MemoryAddReq):
    from memory_embed import add_memory, init_memory_table
    DB = r"D:\timeplay\TimePlay\calendar_backend\calendar.db"
    init_memory_table(DB)
    mid = add_memory(DB, req.text, req.memory_id)
    return {"id": mid, "text": req.text}


@router.post("/search")
def memory_search(req: MemorySearchReq):
    from memory_embed import search_memory, init_memory_table
    DB = r"D:\timeplay\TimePlay\calendar_backend\calendar.db"
    init_memory_table(DB)
    results = search_memory(DB, req.query, top_k=req.top_k)
    return {"query": req.query, "results": [{"score": round(s, 4), "text": t} for s, t in results]}

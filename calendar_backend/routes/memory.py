"""Phase 7: /api/memory/* — 记忆向量搜索路由。

统一走 agent/memory.py 的 sqlite-vec 向量召回（cosine 距离），
不再用旧的 memory_embed.py（n-gram 零依赖嵌入，语义召回差）。

所有返回统一 {status, message, data} 包装 — 和其他路由保持一致。
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/memory", tags=["memory"])


def _wrap(data: dict) -> dict:
    """统一返回包装 {status, message, data}。"""
    return {"status": "ok", "message": "", "data": data}


class MemorySearchReq(BaseModel):
    query: str
    top_k: int = 10


class MemoryAddReq(BaseModel):
    text: str
    category: str = "other"
    key: str = ""


@router.get("/status")
def memory_status():
    """返回记忆表状态 + 向量覆盖度。"""
    import sqlite3
    from agent.memory import list_memory
    from db import DB_PATH, _try_load_vec

    mems = list_memory()
    total = len(mems)
    vec_count = 0
    try:
        conn = sqlite3.connect(str(DB_PATH))
        _try_load_vec(conn)
        row = conn.execute("SELECT COUNT(*) FROM user_memory_vec").fetchone()
        vec_count = row[0] if row else 0
        conn.close()
    except Exception:
        pass

    return _wrap({
        "total": total,
        "vector_count": vec_count,
        "coverage": f"{vec_count}/{total}",
        "db_path": str(DB_PATH),
        "backend": "sqlite-vec (cosine)",
    })


@router.post("/add")
def memory_add(req: MemoryAddReq):
    """添加一条记忆（自动生成 embedding）。"""
    from agent.memory import remember
    key = req.key.strip() or req.text[:8]
    mid = remember(
        category=req.category.strip() or "other",
        key=key,
        value=req.text,
    )
    return _wrap({
        "id": mid, "category": req.category, "key": key, "value": req.text,
    })


@router.post("/search")
def memory_search(req: MemorySearchReq):
    """向量语义搜索（sqlite-vec cosine 距离）。"""
    from agent.memory import recall

    results = recall(query=req.query, limit=req.top_k)
    if not results:
        return _wrap({"query": req.query, "results": []})

    def _to_score(cosine_dist) -> float:
        """cosine 距离 (0=相同, 2=相反) → 相似度 (1=完全匹配, 0=无关)。"""
        if cosine_dist is None:
            return 0.0
        return round(max(0.0, 1.0 - float(cosine_dist) / 2.0), 4)

    return _wrap({
        "query": req.query,
        "backend": "sqlite-vec cosine + FTS5 + LIKE",
        "results": [
            {
                "category": r.get("category", ""),
                "key": r.get("key", ""),
                "value": r.get("value", ""),
                "cosine_dist": round(float(r.get("cosine_dist", 0)), 4) if r.get("cosine_dist") is not None else None,
                "score": _to_score(r.get("cosine_dist")),
            }
            for r in results
        ],
    })


@router.get("/list")
def memory_list():
    """列出全部记忆（给前端面板用）。"""
    from agent.memory import list_memory
    mems = list_memory()
    return _wrap({"total": len(mems), "items": mems})


@router.delete("/forget/{category}/{key}")
def memory_forget(category: str, key: str):
    """删除一条记忆。"""
    from agent.memory import forget
    n = forget(category=category, key=key)
    return _wrap({"deleted": n, "category": category, "key": key})

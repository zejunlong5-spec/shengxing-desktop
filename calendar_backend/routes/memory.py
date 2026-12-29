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
    """返回记忆表状态 + 向量覆盖度（云端表与本地表分别统计）。"""
    import os
    import sqlite3
    from agent.memory import list_memory, _min_sim, _ensure_local_index
    from db import DB_PATH, _try_load_vec

    # 打开面板时顺手把缺的本地向量补齐（本地推理几毫秒一条），覆盖度才是真数
    try:
        _ensure_local_index()
    except Exception:
        pass

    mems = list_memory()
    total = len(mems)
    vec_count = 0
    local_vec_count = 0
    vec_ok = False
    try:
        conn = sqlite3.connect(str(DB_PATH))
        vec_ok = _try_load_vec(conn, log=False)
        row = conn.execute("SELECT COUNT(*) FROM user_memory_vec").fetchone()
        vec_count = row[0] if row else 0
        try:
            row = conn.execute("SELECT COUNT(*) FROM user_memory_vec_local").fetchone()
            local_vec_count = row[0] if row else 0
        except Exception:
            local_vec_count = 0
        conn.close()
    except Exception:
        pass

    provider = "none"
    try:
        from agent import local_embedding as le
        if le.available():
            provider = "local-bge-small-zh"
        elif os.getenv("ZHIPU_API_KEY", "").strip():
            provider = "cloud-zhipu-embedding-3"
    except Exception:
        pass

    return _wrap({
        "total": total,
        "vector_count": vec_count,
        "local_vector_count": local_vec_count,
        "coverage": f"{local_vec_count}/{total}",
        "cloud_coverage": f"{vec_count}/{total}",
        "vec_provider": provider,
        "min_sim": _min_sim(),
        "db_path": str(DB_PATH),
        # 如实上报：sqlite-vec 扩展没装上时，召回实际走 numpy 余弦兜底，不再谎称 sqlite-vec
        "backend": "sqlite-vec (cosine)" if vec_ok else "numpy 余弦兜底（sqlite-vec 扩展不可用）",
    })


@router.post("/reindex")
def memory_reindex():
    """全量重建本地语义向量（换模型或索引文本变更后用）。"""
    from agent.memory import reindex_local
    n = reindex_local()
    return _wrap({"reindexed": n})


@router.post("/add")
def memory_add(req: MemoryAddReq):
    """添加一条记忆（自动生成 embedding）。返回真实主键 id，而不是布尔值。"""
    from agent.memory import remember, get_memory_id
    category = req.category.strip() or "other"
    key = req.key.strip() or req.text[:8]
    remember(
        category=category,
        key=key,
        value=req.text,
    )
    mid = get_memory_id(category=category, key=key)
    return _wrap({
        "id": mid, "category": category, "key": key, "value": req.text,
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

    from db import vec_available

    vec_leg = "sqlite-vec cosine" if vec_available() else "numpy cosine"
    return _wrap({
        "query": req.query,
        "backend": vec_leg + " + FTS5 + LIKE",
        "results": [
            {
                "category": r.get("category", ""),
                "key": r.get("key", ""),
                "value": r.get("value", ""),
                "cosine_dist": round(float(r.get("cosine_dist", 0)), 4) if r.get("cosine_dist") is not None else None,
                # 余弦相似度（1=完全一致）；本地向量命中才有，阈值见 /status 的 min_sim
                "similarity": round(1.0 - float(r["cosine_dist"]), 4) if r.get("cosine_dist") is not None else None,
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

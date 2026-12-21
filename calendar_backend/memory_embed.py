"""Phase 7: 记忆向量扩展 — SQLite-vss + sentence-transformers 轻量嵌入。

降级方案（内存 < 2GB 或不想装 sentence-transformers）：
    用 jieba TF-IDF 加权平均作为"伪嵌入"，存进 SQLite BLOB 列。
    效果不如真正的嵌入，但比纯关键词搜索强得多。

架构：
    memory_embedding 表: id | embedding(BLOB) | dim | text | created_at
    搜索: cosine similarity 排序 top-N

依赖：sqlite-vss（可选）, sentence-transformers（可选）, jieba（必选降级方案）
"""
from __future__ import annotations
import math, os, struct, sqlite3, time
from typing import List, Optional, Tuple

from loguru import logger

# 嵌入维度
DIM = 384

# ── 懒加载嵌入器 ──────────────────────────────────────────────────
_embedder = None
_embedder_type = None  # "transformers" | "tfidf" | None


def _get_embedder():
    """返回一个 embed 函数: (text: str) -> List[float]。"""
    global _embedder, _embedder_type
    if _embedder is not None:
        return _embedder

    # 尝试 sentence-transformers（~100MB，第一次下载模型 ~500MB）
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        _embedder_type = "transformers"
        _embedder = lambda text: model.encode(text, normalize_embeddings=True).tolist()
        logger.info(f"memory_embed: sentence-transformers OK (dim={DIM})")
        return _embedder
    except Exception as e:
        logger.warning(f"sentence-transformers 不可用，降级 TF-IDF: {e}")

    # 降级：纯内置字符 n-gram 哈希投影（零依赖，中文友好）
    # 原理：把文本切成 2-gram / 3-gram 字符对，每个 gram 通过哈希投影到 DIM 维空间
    try:
        import hashlib
        from collections import Counter

        def ngarm_embed(text: str) -> List[float]:
            if not text:
                return [0.0] * DIM
            ngrams = []
            # 2-gram
            for i in range(len(text) - 1):
                ngrams.append(text[i:i+2])
            # 3-gram
            for i in range(len(text) - 2):
                ngrams.append(text[i:i+3])
            if not ngrams:
                return [0.0] * DIM
            tf = Counter(ngrams)
            vec = [0.0] * DIM
            for gram, count in tf.items():
                h = int(hashlib.md5(gram.encode('utf-8')).hexdigest()[:8], 16)
                idx = h % DIM
                sign = 1.0 if (h >> 31) == 0 else -1.0
                vec[idx] += sign * count
            norm = math.sqrt(sum(x * x for x in vec))
            if norm > 1e-9:
                vec = [x / norm for x in vec]
            return vec

        _embedder_type = "ngram"
        _embedder = ngarm_embed
        logger.info("memory_embed: 零依赖 n-gram 哈希投影嵌入 OK")
        return _embedder
    except Exception as e2:
        logger.error(f"嵌入器初始化失败: {e2}")
        _embedder_type = None
        _embedder = lambda text: [0.0] * DIM
        return _embedder


def init_memory_table(db_path: str) -> None:
    """确保 memory_embedding 表存在（幂等）。"""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS memory_embedding (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_id INTEGER,              -- 关联 user_memory.id（如果有的话）
            text TEXT NOT NULL,
            embedding BLOB NOT NULL,        -- float32 * DIM
            dim INTEGER NOT NULL,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mem_text ON memory_embedding(text)")
    conn.commit()
    conn.close()


def _pack(vec: List[float]) -> bytes:
    """float list → float32 BLOB。"""
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack(blob: bytes) -> List[float]:
    return list(struct.unpack(f"<{len(blob)//4}f", blob))


def add_memory(db_path: str, text: str, memory_id: int = -1) -> int:
    """添加一条记忆 embedding。"""
    init_memory_table(db_path)
    embed = _get_embedder()
    vec = embed(text)
    if not vec or all(v == 0 for v in vec):
        return -1

    conn = sqlite3.connect(db_path)
    cur = conn.execute(
        "INSERT INTO memory_embedding (memory_id, text, embedding, dim) VALUES (?,?,?,?)",
        (memory_id, text, _pack(vec), len(vec))
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def search_memory(db_path: str, query: str, top_k: int = 5) -> List[Tuple[float, str]]:
    """语义搜索最相似的记忆。

    Returns: [(score, text), ...] — score 越大越相似（cosine similarity）
    """
    init_memory_table(db_path)
    embed = _get_embedder()
    q_vec = embed(query)
    if not q_vec or all(v == 0 for v in q_vec):
        return []

    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT text, embedding FROM memory_embedding ORDER BY id DESC LIMIT 200").fetchall()
    conn.close()

    results = []
    for text, blob in rows:
        v = _unpack(blob)
        # cosine similarity
        dot = sum(a * b for a, b in zip(q_vec, v))
        results.append((dot, text))

    results.sort(key=lambda x: -x[0])
    return results[:top_k]


def memory_embed_status(db_path: str) -> dict:
    """健康检查。"""
    _get_embedder()  # 触发懒加载，确保 _embedder_type 已设
    try:
        init_memory_table(db_path)
        conn = sqlite3.connect(db_path)
        count = conn.execute("SELECT COUNT(*) FROM memory_embedding").fetchone()[0]
        conn.close()
    except Exception as e:
        count = -1
    return {
        "available": _embedder_type is not None,
        "embedder": _embedder_type or "none",
        "dimension": DIM,
        "db_path": db_path,
        "embedding_count": count,
    }

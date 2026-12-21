"""agent/embedding.py —— 文本向量化（智谱 embedding API）。

用于 sqlite-vec 向量记忆召回。embedding-3 返回 1024 维 float32。
"""
from __future__ import annotations
import os, time, struct
from typing import List, Optional

import requests
from loguru import logger

_API_URL = "https://open.bigmodel.cn/api/paas/v4/embeddings"
_MODEL = "embedding-3"
_CACHE: dict[str, bytes] = {}  # 进程内简单缓存，避免重复调

_DIM = 2048  # embedding-3 实际 2048 维（之前误以为 1024）


def _api_key() -> Optional[str]:
    return os.getenv("ZHIPU_API_KEY", "").strip() or None


def embed(text: str, *, use_cache: bool = True, timeout: float = 8.0) -> Optional[bytes]:
    """单个文本向量化，返回 float32 字节（sqlite-vec BLOB 格式）。失败返回 None。"""
    if not text or not text.strip():
        return None
    if use_cache and text in _CACHE:
        return _CACHE[text]
    key = _api_key()
    if not key:
        logger.warning("embedding: ZHIPU_API_KEY 未配，跳过向量")
        return None
    try:
        t0 = time.time()
        resp = requests.post(
            _API_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": _MODEL, "input": text[:2000]},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        vec = data["data"][0]["embedding"]  # List[float]
        blob = struct.pack(f"<{_DIM}f", *vec)
        logger.debug(f"embedding: {_DIM}d, {time.time()-t0:.2f}s, text={text[:20]}")
        if use_cache:
            _CACHE[text] = blob
        return blob
    except Exception as e:  # noqa: BLE001
        logger.warning(f"embedding 失败: {e}")
        return None


def embed_batch(texts: List[str], *, timeout: float = 15.0) -> List[Optional[bytes]]:
    """批量向量化，返回与输入等长的 list（失败项为 None）。"""
    if not texts:
        return []
    key = _api_key()
    if not key:
        logger.warning("embedding batch: ZHIPU_API_KEY 未配")
        return [None] * len(texts)
    # 先从缓存拿
    results: List[Optional[bytes]] = [_CACHE.get(t) for t in texts]
    missing_idx = [i for i, v in enumerate(results) if v is None]
    if not missing_idx:
        return results
    missing = [texts[i][:2000] for i in missing_idx]
    try:
        resp = requests.post(
            _API_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": _MODEL, "input": missing},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        embeddings_by_idx = {
            item["index"]: struct.pack(f"<{_DIM}f", *item["embedding"])
            for item in data["data"]
        }
        for i, orig_idx in enumerate(missing_idx):
            blob = embeddings_by_idx.get(i)
            if blob:
                results[orig_idx] = blob
                _CACHE[texts[orig_idx]] = blob
    except Exception as e:  # noqa: BLE001
        logger.warning(f"embedding batch 失败: {e}")
    return results


def clear_cache() -> None:
    _CACHE.clear()

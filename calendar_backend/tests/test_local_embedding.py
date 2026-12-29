"""本地语义向量（BGE-small-zh）单元测试。

覆盖：
1. 纯 Python WordPiece 分词：中文逐字、[CLS]/[SEP]、未知字符落 [UNK]。
2. 向量形状与归一化。
3. 语义区分度：相关查询明显高于无关查询（阈值 0.40 的依据）。
4. 记忆召回真的走本地语义索引：语义命中能捞回、字面无关的查询不塞垃圾。
5. /api/memory/status 报告本地向量覆盖度、/api/memory/reindex 能重建。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

import agent.memory as mem
from agent import local_embedding as le

pytestmark = pytest.mark.skipif(
    not (le.MODEL_PATH.exists() and le.VOCAB_PATH.exists()),
    reason="本地向量模型文件不在仓库内（models/bge_small_zh）",
)


@pytest.fixture(autouse=True)
def _clean_local_index_state(monkeypatch):
    """每个用例前清掉「已补齐」标记，并关掉写记忆时的后台向量线程。"""
    mem._LOCAL_INDEX_DONE.clear()
    monkeypatch.setattr(mem, "_upsert_vec_async", lambda *a, **k: None)
    yield
    mem._LOCAL_INDEX_DONE.clear()


def test_tokenizer_basics():
    assert le.available()
    vocab = le._VOCAB or {}
    ids = le.encode("你好")
    assert ids[0] == vocab["[CLS]"] and ids[-1] == vocab["[SEP]"]
    # 中文逐字：你好 → 2 个 token
    assert len(ids) == 4
    # 未知字符落 [UNK]
    assert vocab["[UNK]"] in le.encode("\U0001F600")


def test_embed_shape_and_normalized():
    blob = le.embed("我叫什么名字")
    assert blob is not None
    assert len(blob) == le.DIM * 4
    assert abs(le.cosine(blob, blob) - 1.0) < 1e-3
    assert le.embed("   ") is None


def test_semantic_separation():
    q = le.embed("我叫什么名字")
    hit = le.embed(le.index_text("person", "name", "龙泽俊"))
    miss = le.embed(le.index_text("preference", "seat", "靠窗"))
    noise = le.embed("今天天气怎么样")
    assert le.cosine(q, hit) > le.cosine(q, miss)
    # 无关查询与任何记忆的相似度都应低于阈值
    assert le.cosine(noise, hit) < mem._min_sim()
    assert le.cosine(noise, miss) < mem._min_sim()


def test_recall_uses_local_semantic_index():
    mem.remember("person", "name", "龙泽俊")
    mem.remember("preference", "seat", "靠窗")
    mem.remember("location", "home", "武汉光谷软件园")

    rows = mem.recall(query="我叫什么名字")
    keys = {(r["category"], r["key"]) for r in rows}
    assert ("person", "name") in keys
    # 语义命中带 cosine_dist（本地向量），说明走的是向量那一路
    name_row = next(r for r in rows if r["key"] == "name")
    assert name_row.get("cosine_dist") is not None

    # 字面无关 + 语义无关 → 不应硬塞记忆进来
    rows_noise = mem.recall(query="今天天气怎么样")
    assert rows_noise == []


def test_recall_literal_still_works():
    mem.remember("preference", "seat", "靠窗")
    rows = mem.recall(query="靠窗")
    assert rows and rows[0]["value"] == "靠窗"


def test_reindex_local_rebuilds_all():
    mem.remember("person", "name", "龙泽俊")
    mem.remember("route", "common_route", "武汉↔长沙")
    assert mem.reindex_local() == 2
    # 重建后语义召回照常可用
    rows = mem.recall(query="我的常用路线")
    assert any(r["key"] == "common_route" for r in rows)


def test_status_and_reindex_routes():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.memory import router

    mem.remember("person", "name", "龙泽俊")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)

    r = c.post("/api/memory/reindex")
    assert r.status_code == 200
    assert r.json()["data"]["reindexed"] == 1

    s = c.get("/api/memory/status").json()["data"]
    assert s["total"] == 1
    assert s["local_vector_count"] == 1
    assert s["vec_provider"] == "local-bge-small-zh"
    assert s["coverage"] == "1/1"


def test_remember_async_index_is_written(monkeypatch):
    """不关掉后台线程时，remember 之后本地向量应被补上（异步也很快）。"""
    monkeypatch.undo()  # 恢复真实 _upsert_vec_async
    mem._LOCAL_INDEX_DONE.clear()
    mem.remember("person", "nickname", "阿杰")
    import time

    for _ in range(40):
        time.sleep(0.05)
        with __import__("db").get_db() as conn:
            n = conn.execute("SELECT COUNT(*) FROM user_memory_vec_local").fetchone()[0]
        if n:
            break
    assert n == 1

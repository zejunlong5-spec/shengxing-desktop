"""记忆向量召回兜底测试（2026-12-29 新增）。

背景：打包运行时曾漏装 sqlite-vec 扩展（site-packages 只剩 dist-info + 空目录），
`_query_vec` 直接 return None → 记忆语义召回整条静默失效、只剩 FTS5 字面匹配，
而 /api/memory/status 还硬编码上报 "sqlite-vec (cosine)"。
本文件锁定三件事：
1. sqlite-vec 不可用时 `_query_vec` 走 numpy 余弦兜底，结果字段与排序和扩展路径一致；
2. `_try_load_vec` / `vec_available` 如实返回扩展是否可用；
3. `/api/memory/status` 的 backend 字段按实测能力上报，不再谎称 sqlite-vec。
"""
from __future__ import annotations

import os
import sqlite3
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

import db as db_mod
import agent.memory as mem
from agent import local_embedding as le


def _f32(*vals):
    return struct.pack(f"<{len(vals)}f", *vals)


def _insert_memory_with_vec(category, key, value, blob):
    with db_mod.get_db() as conn:
        cur = conn.execute(
            "INSERT INTO user_memory (user_id, category, key, value) VALUES (?, ?, ?, ?)",
            (mem.DEFAULT_USER, category, key, value),
        )
        mid = cur.lastrowid
        conn.execute(
            "INSERT INTO user_memory_vec_local (memory_id, embedding) VALUES (?, ?)",
            (mid, blob),
        )
    return mid


@pytest.fixture
def no_sqlite_vec(monkeypatch):
    """模拟打包运行时缺 sqlite-vec 扩展：import sqlite_vec 抛 ImportError。"""
    monkeypatch.setitem(sys.modules, "sqlite_vec", None)
    yield


def test_query_vec_numpy_fallback_orders_by_cosine(no_sqlite_vec):
    _insert_memory_with_vec("person", "name", "龙泽俊", _f32(1.0, 0.0, 0.0))
    _insert_memory_with_vec("preference", "seat", "靠窗", _f32(0.0, 1.0, 0.0))

    rows = mem._query_vec("user_memory_vec_local", _f32(1.0, 0.0, 0.0), mem.DEFAULT_USER, 5)

    assert rows is not None, "numpy 兜底不应返回 None"
    assert [r["key"] for r in rows] == ["name", "seat"]
    assert rows[0]["cosine_dist"] == pytest.approx(0.0, abs=1e-5)
    assert rows[1]["cosine_dist"] == pytest.approx(1.0, abs=1e-5)
    # 字段与 sqlite-vec 路径一致（_filter_by_similarity / 面板都按这些键读）
    for k in ("category", "key", "value", "updated_at", "cosine_dist"):
        assert k in rows[0]


def test_query_vec_numpy_fallback_respects_limit_and_norm(no_sqlite_vec):
    # 非单位向量：余弦只和方向有关，模长不影响排序/距离
    _insert_memory_with_vec("a", "k1", "v1", _f32(10.0, 0.0))
    _insert_memory_with_vec("a", "k2", "v2", _f32(1.0, 1.0))
    rows = mem._query_vec("user_memory_vec_local", _f32(2.0, 0.0), mem.DEFAULT_USER, 1)
    assert rows is not None and len(rows) == 1 and rows[0]["key"] == "k1"
    assert rows[0]["cosine_dist"] == pytest.approx(0.0, abs=1e-5)

    rows2 = mem._query_vec("user_memory_vec_local", _f32(2.0, 0.0), mem.DEFAULT_USER, 5)
    assert rows2[1]["key"] == "k2"
    assert rows2[1]["cosine_dist"] == pytest.approx(1.0 - 2 ** -0.5, abs=1e-5)


def test_try_load_vec_reports_false_when_missing(no_sqlite_vec):
    conn = sqlite3.connect(":memory:")
    try:
        assert db_mod._try_load_vec(conn, log=False) is False
    finally:
        conn.close()
    assert db_mod.vec_available() is False


def test_try_load_vec_reports_true_when_installed():
    pytest.importorskip("sqlite_vec")
    conn = sqlite3.connect(":memory:")
    try:
        assert db_mod._try_load_vec(conn, log=False) is True
        assert conn.execute("SELECT vec_distance_cosine(?, ?)", (_f32(1.0, 0.0), _f32(1.0, 0.0))).fetchone()[0] == pytest.approx(0.0)
    finally:
        conn.close()
    assert db_mod.vec_available() is True


def test_memory_status_backend_field_is_honest(monkeypatch):
    from routes.memory import memory_status

    monkeypatch.setattr(mem, "_ensure_local_index", lambda *a, **k: 0)
    monkeypatch.setattr(db_mod, "_try_load_vec", lambda conn, log=True: False)
    env = memory_status()
    data = env["data"] if "data" in env else env
    assert data["backend"].startswith("numpy")
    assert "sqlite-vec 扩展不可用" in data["backend"]

    monkeypatch.setattr(db_mod, "_try_load_vec", lambda conn, log=True: True)
    env = memory_status()
    data = env["data"] if "data" in env else env
    assert data["backend"] == "sqlite-vec (cosine)"


def test_recall_semantic_works_without_sqlite_vec(no_sqlite_vec, monkeypatch):
    """真实本地 BGE 模型 + 缺 sqlite-vec：语义召回仍能捞回「我叫什么名字」→ name。"""
    if not (le.MODEL_PATH.exists() and le.VOCAB_PATH.exists()):
        pytest.skip("本地向量模型文件不在仓库内（models/bge_small_zh）")
    mem._LOCAL_INDEX_DONE.clear()
    monkeypatch.setattr(mem, "_upsert_vec_async", lambda *a, **k: None)
    mem.remember("person", "name", "龙泽俊")
    mem.remember("preference", "seat", "靠窗")

    rows = mem.recall(query="我叫什么名字")
    keys = {(r["category"], r["key"]) for r in rows}
    assert ("person", "name") in keys
    name_row = next(r for r in rows if r["key"] == "name")
    assert name_row.get("cosine_dist") is not None
    assert name_row["cosine_dist"] == pytest.approx(1.0 - le.cosine(le.embed("我叫什么名字"), le.embed(le.index_text("person", "name", "龙泽俊"))), abs=1e-4)
    # 字面无关 + 语义无关 → 不硬塞
    assert mem.recall(query="今天天气怎么样") == []
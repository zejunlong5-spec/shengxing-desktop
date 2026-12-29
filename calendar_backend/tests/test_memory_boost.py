"""记忆增强（本轮）单元测试。

覆盖三件事：
1. 自动提取覆盖面扩大：身高/体重/生日/过敏/忌口/语速/方言/紧急联系人/带关系的电话。
2. 疑问句仍然不提取（避免把提问当成事实存进去）。
3. 双路召回：向量结果与全文命中合并去重，而不是"有向量就丢掉字面命中"。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

import agent.memory as mem


@pytest.fixture(autouse=True)
def _no_embedding_network(monkeypatch):
    """记忆写入会后台调云端 embedding；单测里关掉，避免真实请求与 429 噪声。"""
    monkeypatch.setattr(mem, "_upsert_vec_async", lambda *a, **k: None)


def _extracted(text: str):
    return {(i["category"], i["key"]): i["value"] for i in mem.auto_extract(text)}


def test_extracts_health_and_body_facts():
    got = _extracted("我身高174厘米，体重190斤，生日是7月6日。")
    assert got[("other", "height")] == "174厘米"
    assert got[("other", "weight")] == "190斤"
    # 每轮最多 3 条，第三条可能被截断，单独再测
    assert ("other", "birthday") in _extracted("我的生日是7月6号。")


def test_extracts_allergy_and_avoid_food():
    assert _extracted("我对花生过敏。")[("preference", "allergy")] == "花生"
    assert _extracted("我不吃辣。")[("preference", "avoid_food")] == "辣"


def test_extracts_voice_speed_and_dialect():
    assert _extracted("你说话慢一点。")[("preference", "voice_speed")] == "慢一点"
    assert _extracted("我平时说武汉话。")[("preference", "dialect")] == "武汉话"


def test_extracts_emergency_contact():
    assert _extracted("紧急联系人是我姐姐。")[("person", "emergency_contact")] == "我姐姐"


def test_extracts_phone_with_relation_key():
    got = _extracted("我妈妈电话是13812345678。")
    assert got[("person", "phone_妈妈")] == "妈妈13812345678"


def test_extracts_phone_without_relation():
    got = _extracted("我的手机号13900001111。")
    assert got[("person", "phone_other")] == "13900001111"


def test_questions_are_still_ignored():
    assert mem.auto_extract("我身高多少？") == []
    assert mem.auto_extract("我妈妈电话是多少") == []
    assert mem.auto_extract("我生日是哪天？") == []


def test_legacy_patterns_still_work():
    assert _extracted("我家在武汉。")[("location", "home")] == "武汉"
    assert _extracted("我常坐G1234次回家。")[("route", "train")] == "G1234"


def test_auto_extract_returns_dict_items():
    items = mem.auto_extract("我身高174厘米。")
    assert items and isinstance(items[0], dict)
    assert set(items[0]) == {"category", "key", "value"}


def test_max_per_round_is_respected():
    text = "我身高174厘米，体重190斤，生日是7月6日，我对花生过敏，我不吃辣。"
    items = mem.auto_extract(text)
    assert len(items) <= mem._MAX_PER_ROUND


def test_hybrid_recall_merges_vector_and_fts(monkeypatch):
    vec_rows = [{"category": "preference", "key": "seat", "value": "靠窗", "cosine_dist": 0.2}]
    fts_rows = [
        {"category": "preference", "key": "seat", "value": "靠窗"},          # 重复，应去重
        {"category": "location", "key": "home", "value": "武汉"},            # 字面命中，应补位
    ]
    monkeypatch.setattr(mem, "_vec_search", lambda *a, **k: vec_rows)
    monkeypatch.setattr(mem, "_fts_search", lambda *a, **k: fts_rows)

    rows = mem.recall(query="靠窗")
    keys = [(r["category"], r["key"]) for r in rows]
    assert keys == [("preference", "seat"), ("location", "home")]
    # 向量结果保留 cosine_dist，全文结果没有该字段
    assert rows[0]["cosine_dist"] == 0.2
    assert "cosine_dist" not in rows[1]


def test_hybrid_recall_falls_back_when_both_empty(monkeypatch):
    monkeypatch.setattr(mem, "_vec_search", lambda *a, **k: None)
    monkeypatch.setattr(mem, "_fts_search", lambda *a, **k: None)
    mem.remember("location", "home", "武汉")
    rows = mem.recall(query="武汉")
    assert rows and rows[0]["value"] == "武汉"  # 退回 LIKE


def test_get_memory_id_returns_real_primary_key():
    assert mem.get_memory_id("preference", "seat") is None
    mem.remember("preference", "seat", "靠窗")
    mid = mem.get_memory_id("preference", "seat")
    assert isinstance(mid, int) and mid > 0


def test_memory_add_route_returns_real_id():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.memory import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.post("/api/memory/add", json={"text": "靠窗", "category": "preference", "key": "seat"})
    assert r.status_code == 200
    data = r.json()["data"]
    assert isinstance(data["id"], int) and data["id"] > 0
    assert data["key"] == "seat"

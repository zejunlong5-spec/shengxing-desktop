"""跨会话长期记忆检索 agent/session_memory.py（2026-12-29 新增）

背景：user_memory 只有几条结构化事实；chat_messages 里几百条真实对话从没被用于回忆。
用户说「上次我们聊的那个…」时助手完全想不起来。本文件验证这条新链路：
关键词路 + 本地语义向量路、测试会话隔离、当前会话隔离、工具与 prompt 出口。

会话 id 约定（实测真库）：真实用户会话是 `sess_<hex>` 与 `default`；
其余（e2e_/battery_/dia2/smoke-test-*/flight/train/brand/fix/mem…）都是测试会话。
"""

import json

import pytest

import agent.tools as T
from agent import chat_store
from agent import session_memory as SM
from db import get_db


@pytest.fixture
def kw_only(monkeypatch):
    """只用关键词路（避免后台线程写向量，测试更确定）。"""
    monkeypatch.setenv("SESSION_MEMORY", "1")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "0")
    yield


def _seed(session_id, role, content, **extra):
    msg = {"role": role, "content": content}
    msg.update(extra)
    return chat_store.append_message(session_id, msg)


# ── 检索词 ──────────────────────────────────────────────────────────────────
def test_terms_extracts_bigrams_and_words():
    terms = SM._terms("上次说的 G1234 长沙高铁")
    assert "g1234" in terms
    assert "长沙" in terms
    assert "高铁" in terms
    assert "我们" not in SM._terms("我们")


def test_terms_short_query_adds_single_chars():
    assert "票" in SM._terms("票")


def test_human_time():
    assert SM.human_time("2026-12-28 21:03:11") == "12月28日21点"
    assert SM.human_time("2026-12-28T09:00:00") == "12月28日9点"
    assert SM.human_time("") == "以前"


# ── 会话白/黑名单 ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("sid", [
    "e2e_d2_3", "e2e-tools", "e2e-desc", "battery_9", "mem_test_1", "mem_ask_2", "mem",
    "brand_new_1", "brand_9", "smoke-test-20261228", "smoke_test_llm_2", "test_x", "probe_1",
    "dia", "dia2", "dia3", "dialect", "flight", "train_1", "fix_2",
])
def test_observed_test_sessions_are_excluded(sid):
    assert SM._is_test_session(sid) is True, sid


@pytest.mark.parametrize("sid", ["sess_0bab2c88b5b4", "sess_abc", "default"])
def test_real_sessions_are_allowed(sid):
    assert SM._is_real_session(sid) is True, sid


def test_unknown_session_is_conservative(monkeypatch):
    assert SM._is_test_session("my_custom_session") is True     # 严格模式默认
    monkeypatch.setenv("SESSION_MEMORY_STRICT", "0")
    assert SM._is_real_session("my_custom_session") is True


def test_prefix_match_is_whole_token():
    # mem 命中 mem/mem_test_1/mem2，但不能误伤 memory
    assert SM._matches_prefix("mem", "mem") is True
    assert SM._matches_prefix("mem_test_1", "mem") is True
    assert SM._matches_prefix("mem2", "mem") is True
    assert SM._matches_prefix("memory", "mem") is False


# ── 关键词路 ────────────────────────────────────────────────────────────────
def test_search_finds_past_session(kw_only):
    _seed("sess_old111", "user", "我想买去长沙的高铁票，最好上午出发")
    _seed("sess_old111", "assistant", "好的，长沙南站上午有两趟车")
    _seed("sess_other22", "user", "今天天气怎么样")

    rows = SM.search("长沙高铁票", limit=3, exclude_session="sess_new333")
    assert rows, "应该能回忆到以前聊过的长沙高铁"
    assert rows[0]["session_id"] == "sess_old111"
    assert "长沙" in rows[0]["snippet"]
    assert rows[0]["when"]


def test_search_excludes_current_session(kw_only):
    _seed("sess_cur", "user", "我想买去长沙的高铁票")
    assert SM.search("长沙高铁票", exclude_session="sess_cur") == []


def test_search_excludes_test_sessions(kw_only):
    _seed("e2e_d2_3", "user", "明天下午两点陪家里人克医院")
    _seed("battery_9", "user", "长沙高铁票帮我查一下")
    _seed("smoke-test-20261228", "user", "长沙高铁票帮我查一下")
    _seed("dia2", "user", "长沙高铁票帮我查一下")
    assert SM.search("长沙高铁票") == [], "测试会话绝不能进长期记忆"


def test_search_excludes_tool_intermediate_assistant(kw_only):
    _seed("sess_aaa", "assistant", "长沙高铁票查询中",
          tool_calls=[{"id": "x", "name": "query_trains"}])
    assert SM.search("长沙高铁票") == []


def test_search_ignores_too_short_messages(kw_only):
    _seed("sess_aaa", "user", "好")
    _seed("sess_aaa", "user", "行")
    assert SM.search("好的行") == []


def test_search_requires_min_query_len(kw_only):
    _seed("sess_aaa", "user", "我想买去长沙的高铁票")
    assert SM.search("票") == []
    assert SM.search("") == []


def test_two_char_query_is_allowed(kw_only):
    """「上次说的高铁」这种短问也要能回忆（关键词够用就不该被长度门槛挡住）。"""
    _seed("sess_aaa", "user", "我想买去长沙的高铁票")
    rows = SM.search("高铁")
    assert rows and "高铁" in rows[0]["snippet"]


@pytest.mark.parametrize("q", ["好的", "谢谢", "可以", "小伴", "什么", "帮我"])
def test_trivial_queries_do_not_trigger_recall(kw_only, q):
    _seed("sess_aaa", "user", "我想买去长沙的高铁票，好的谢谢可以")
    assert SM.search(q) == [], f"「{q}」是纯应答/指令，不该塞历史进 prompt"


def test_search_disabled_by_env(monkeypatch):
    monkeypatch.setenv("SESSION_MEMORY", "0")
    _seed("sess_aaa", "user", "我想买去长沙的高铁票")
    assert SM.search("长沙高铁票") == []
    assert SM.format_history_block("长沙高铁票") == ""


def test_search_no_match_returns_empty(kw_only):
    _seed("sess_aaa", "user", "今天天气怎么样")
    assert SM.search("长沙高铁票") == []


def test_format_history_block_shape(kw_only):
    _seed("sess_old111", "user", "我想买去长沙的高铁票，最好上午出发")
    block = SM.format_history_block("长沙高铁票", exclude_session="sess_new333")
    assert "以前的对话" in block
    assert "长沙" in block
    assert "以本轮为准" in block


def test_format_history_block_empty_when_nothing(kw_only):
    _seed("sess_old111", "user", "今天天气怎么样")
    assert SM.format_history_block("长沙高铁票") == ""


# ── 语义向量路 ──────────────────────────────────────────────────────────────
def test_index_one_writes_vector(monkeypatch):
    monkeypatch.setenv("SESSION_MEMORY", "1")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "1")
    if not SM._vec_enabled():
        pytest.skip("本地向量模型不可用")
    _seed("sess_vec", "user", "我膝盖做了手术，医生说三个月不能剧烈运动")
    with get_db() as conn:
        mid = conn.execute("SELECT id FROM chat_messages ORDER BY id DESC LIMIT 1").fetchone()["id"]
    assert SM._index_one(int(mid), "我膝盖做了手术，医生说三个月不能剧烈运动") is True
    with get_db() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM chat_message_vec_local WHERE message_id = ?", (mid,)
        ).fetchone()["c"]
    assert n == 1


def test_backfill_indexes_unindexed(monkeypatch):
    monkeypatch.setenv("SESSION_MEMORY", "1")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "0")   # 入库时先别让后台线程写向量
    _seed("sess_bf", "user", "我常坐G1234次回家")
    _seed("sess_bf", "assistant", "好的，G1234次已经记住了")
    _seed("e2e_x", "user", "测试会话不该被索引")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "1")
    if not SM._vec_enabled():
        pytest.skip("本地向量模型不可用")
    done = SM.backfill_vectors(limit=50)
    assert done == 2, "只索引真实会话的 2 条"
    assert SM.stats()["indexed"] == 2


def test_backfill_not_starved_by_newer_test_sessions(monkeypatch):
    """回归：真实消息比测试会话旧时，回填不能被「最近 N 条」窗口饿死。

    2026-12-29 实测真库：204 条 user/assistant 里真实会话只有 11 条，且大多比测试会话旧。
    原实现按 id 倒序取 limit 条、再在 Python 里剔测试会话 → 窗口里全是测试噪音，
    真实消息一条都轮不到，回填返回 0，「回忆以前」成了摆设。
    """
    monkeypatch.setenv("SESSION_MEMORY", "1")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "0")   # 入库时先别让后台线程写向量
    _seed("sess_old_real", "user", "我常坐G1234次回家")
    for i in range(5):
        _seed("e2e_noise", "user", f"测试噪音第{i}条不该被索引")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "1")
    if not SM._vec_enabled():
        pytest.skip("本地向量模型不可用")
    done = SM.backfill_vectors(limit=2)
    assert done == 1, "窗口里全是测试会话时也要把真实消息索引到"
    assert SM.stats()["indexed"] == 1


def test_semantic_recall_without_keyword_overlap(monkeypatch):
    """关键词一个都命不中时，语义路要能把相关的那条捞回来。"""
    monkeypatch.setenv("SESSION_MEMORY", "1")
    monkeypatch.setenv("SESSION_MEMORY_VEC", "1")
    if not SM._vec_enabled():
        pytest.skip("本地向量模型不可用")
    _seed("sess_sem1", "user", "我膝盖做了手术，医生说三个月不能剧烈运动")
    _seed("sess_sem2", "user", "今天中午吃了热干面")
    SM.backfill_vectors(limit=50)

    q = "腿伤什么时候能跑步"
    assert not [t for t in SM._terms(q) if t in "我膝盖做了手术医生说三个月不能剧烈运动"]
    monkeypatch.setattr(SM, "SEM_MIN", 0.30)
    rows = SM.search(q, limit=3)
    assert rows, "语义路应该能捞回膝盖手术那条"
    assert "膝盖" in rows[0]["snippet"]
    assert rows[0]["sem"] > 0.3


def test_stats_shape():
    st = SM.stats()
    assert set(st) >= {"enabled", "vec_enabled", "messages", "indexed"}
    assert isinstance(st["messages"], int)


# ── 工具出口 ────────────────────────────────────────────────────────────────
def test_search_history_tool_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "search_history" in names
    assert T.get_tool_label("search_history") == "翻以前的对话"


def test_search_history_tool_returns_items(kw_only):
    _seed("sess_old111", "user", "我想买去长沙的高铁票")
    d = json.loads(T._search_history({"query": "长沙高铁票"}, "sess_new333"))
    assert d["ok"] is True
    assert d["data"]["count"] >= 1
    assert "长沙" in d["msg"]


def test_search_history_tool_miss_is_honest(kw_only):
    _seed("sess_old111", "user", "今天天气怎么样")
    d = json.loads(T._search_history({"query": "长沙高铁票"}, "sess_new333"))
    assert d["ok"] is False
    assert "没找到" in d["msg"]


def test_search_history_tool_requires_query():
    d = json.loads(T._search_history({}, "sess_new333"))
    assert d["ok"] is False

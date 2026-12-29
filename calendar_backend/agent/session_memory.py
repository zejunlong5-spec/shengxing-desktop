"""agent/session_memory.py —— 跨会话长期记忆检索（2026-12-29 新增）

为什么需要它
------------
`user_memory` 只有几条结构化事实（家/公司/偏好…），而 `chat_messages` 里已经存了几百条
真实对话。用户说「上次我们聊的那个…」「我之前问过的那个事呢」时，助手现在完全想不起来——
记忆只覆盖了「事实」，没覆盖「经历」。这就是「记忆量不够」的真正缺口。

本模块把历史会话变成可检索的长期记忆：

1. **关键词路**：中文二元组 + 英文/数字词，扫最近 N 条 user/assistant 消息打分；
2. **语义路（可选）**：消息入库时后台把内容写成本地 BGE 向量（`chat_message_vec_local`），
   查询时只 embedding 一次，用 numpy 做余弦重排——零密钥、零联网、断网可用；
3. **严格排除**：测试会话（e2e_/battery_/mem_test_/brand_new_/smoke_/test_/probe_）、
   当前会话、工具中间消息、太短的消息；
4. **两种出口**：给 system prompt 的短块（`format_history_block`）、
   给 LLM 主动调用的 `search_history` 工具（`search`）。

开关：`SESSION_MEMORY=0` 关整条链路；`SESSION_MEMORY_VEC=0` 只用关键词路。
任何一步失败都静默降级，绝不能让「回忆以前」把正常对话搞崩。
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from loguru import logger

from db import get_db

# ── 开关与预算 ──────────────────────────────────────────────────────────────
SCAN_LIMIT = 800            # 每次最多扫最近这么多条消息
TIME_BUDGET_S = 0.6         # 单次检索时间预算（语音助手不能为回忆卡顿）
MIN_QUERY_LEN = 2           # 两个字以上的提问也允许回忆（「上次说的高铁」）
MIN_CONTENT_LEN = 6         # 太短的消息不索引/不召回
SNIPPET_CHARS = 160
BLOCK_MAX_CHARS = 700
DEFAULT_LIMIT = 3
SEM_MIN = 0.45              # 语义命中阈值（与记忆向量 0.40 同量级，略严）
KW_MIN_HITS = 2             # 关键词至少命中几个词才算相关

# 测试/巡检产生的会话，绝不能进长期记忆。
# 2026-12-29 实测真库里的会话前缀：battery / e2e / e2e-tools / e2e-desc / dia / dia2 / dia3 /
# dialect / flight / train / brand / brand_new / mem / mem_test / fix / smoke-test-*，
# 真实用户会话只有 sess_<hex> 和 default。未知 id 一律按测试处理（宁缺勿滥），
# 需要放开可设 SESSION_MEMORY_STRICT=0。
REAL_SESSION_PREFIXES = ("sess_",)
REAL_SESSION_IDS = {"default"}
TEST_SESSION_PREFIXES = (
    "e2e", "battery", "mem", "brand", "brand_new", "smoke", "test", "probe",
    "dia", "dialect", "flight", "train", "fix", "qa", "check", "verify", "bench",
    "load", "stress", "demo", "tools", "desc", "ocr", "asr", "tts", "voice", "sign", "face",
)

_STOP_CHARS = set("的了我你他她它是在有和就都也还又要会能去来说看听这那个上下里外吗呢吧啊哦嗯呀嘛")
_STOP_TERMS = {"什么", "怎么", "怎样", "为什么", "可以", "一下", "一个", "我们", "你们", "他们",
               "这个", "那个", "现在", "今天", "明天", "昨天", "时候", "地方", "东西", "事情",
               "知道", "不是", "没有", "帮我", "请问", "麻烦", "然后", "因为", "所以", "但是",
               "如果", "还是", "已经", "需要", "想要", "能不能", "是不是", "好不好", "可以吗"}
# 纯应答/指令：这种话不该触发「回忆以前」，否则每次「好的」都塞一堆历史进 prompt
_TRIVIAL_QUERIES = {
    "好", "好的", "可以", "行", "对", "嗯", "哦", "啊", "在", "是", "不", "不是", "没有",
    "谢谢", "你好", "您好", "是的", "知道了", "明白", "没问题", "不用了", "算了", "继续",
    "开始", "结束", "退出", "关闭", "打开", "取消", "停", "再来", "小伴", "声行", "拜拜", "再见",
    "帮我", "请问", "什么", "怎么", "为什么", "在哪里", "多少",
}


def is_enabled() -> bool:
    return os.environ.get("SESSION_MEMORY", "1") != "0"


def _vec_enabled() -> bool:
    if os.environ.get("SESSION_MEMORY_VEC", "1") == "0":
        return False
    try:
        from agent import local_embedding as le
        return bool(le.available())
    except Exception:  # noqa: BLE001
        return False


# ── 文本工具 ────────────────────────────────────────────────────────────────
def _terms(query: str) -> List[str]:
    """把查询拆成检索词：ASCII/数字词 + 中文二元组（查询很短时补单字）。"""
    q = (query or "").strip().lower()
    if not q:
        return []
    terms: set[str] = set()
    for m in re.finditer(r"[a-z0-9]{2,}", q):
        terms.add(m.group(0))
    runs = re.findall(r"[\u4e00-\u9fa5]+", q)
    for run in runs:
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg in _STOP_TERMS:
                continue
            if all(ch in _STOP_CHARS for ch in bg):
                continue
            terms.add(bg)
    if len(re.sub(r"[^\u4e00-\u9fa5]", "", q)) <= 3:
        for ch in re.findall(r"[\u4e00-\u9fa5]", q):
            if ch not in _STOP_CHARS:
                terms.add(ch)
    return sorted(terms)


def _snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
    one = re.sub(r"\s+", " ", (text or "").strip())
    if len(one) > limit:
        one = one[:limit].rstrip() + "…"
    return one


def human_time(created_at: str) -> str:
    """'2026-12-28 21:03:11' → '12月28日21点'（念出来好懂）。"""
    try:
        s = (created_at or "").replace("T", " ").strip()
        date_part, _, time_part = s.partition(" ")
        y, mo, d = date_part.split("-")[:3]
        hour = (time_part or "0").split(":")[0]
        return f"{int(mo)}月{int(d)}日{int(hour)}点"
    except Exception:  # noqa: BLE001
        return (created_at or "")[:10] or "以前"


def _norm_session(session_id: str) -> str:
    return (session_id or "").strip().lower().replace("-", "_")


def _matches_prefix(sid: str, prefix: str) -> bool:
    """前缀必须整体匹配：'mem' 命中 mem/mem_test_1/mem2，但不命中 memory。"""
    if sid == prefix:
        return True
    if sid.startswith(prefix):
        rest = sid[len(prefix):len(prefix) + 1]
        return rest in "_0123456789"
    return False


def _is_real_session(session_id: str) -> bool:
    """这个会话是不是真实用户的（测试会话一律排除）。"""
    sid = _norm_session(session_id)
    if not sid:
        return False
    if sid in REAL_SESSION_IDS or sid.startswith(REAL_SESSION_PREFIXES):
        return True
    if any(_matches_prefix(sid, p) for p in TEST_SESSION_PREFIXES):
        return False
    # 未知 id：严格模式下当测试处理，避免把巡检/脚本会话灌进长期记忆
    return os.environ.get("SESSION_MEMORY_STRICT", "1") == "0"


def _is_test_session(session_id: str) -> bool:
    return not _is_real_session(session_id)


def _real_session_sql() -> tuple:
    """严格模式下把「只要真实会话」下推到 SQL，返回 (SQL 片段, 参数)。

    2026-12-29 实测：回填和召回都按 id 倒序取最近 N 条、再在 Python 里剔测试会话。
    真库里最近 200 条几乎全是 e2e/巡检会话（204 条 user/assistant 里真实只有 11 条），
    真实消息一条都轮不到 —— 回填返回 0、召回返回空，「回忆以前」成了摆设。
    严格模式下真实会话只有 sess_*/default，可以直接在 SQL 里筛，Python 侧再兜一层。
    宽松模式（未知 id 也算真实）不能下推，返回空片段保持原行为。
    """
    if os.environ.get("SESSION_MEMORY_STRICT", "1") == "0":
        return "", []
    # _norm_session 会小写并把 '-' 归一成 '_'，库里两种写法都要覆盖
    clauses = [
        "LOWER(m.session_id) LIKE ? ESCAPE '\\'",
        "LOWER(m.session_id) LIKE ? ESCAPE '\\'",
        "LOWER(m.session_id) = ?",
    ]
    params = ["sess\\_%", "sess-%", "default"]
    return " AND (" + " OR ".join(clauses) + ")", params


# ── 向量索引 ────────────────────────────────────────────────────────────────
_TABLE_READY = False


def _ensure_table() -> None:
    """懒建表：老库/从备份恢复的库没有这张表时，功能不该整条静默失效。"""
    global _TABLE_READY
    if _TABLE_READY:
        return
    with get_db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_message_vec_local (
                   message_id INTEGER PRIMARY KEY,
                   embedding  BLOB,
                   FOREIGN KEY (message_id) REFERENCES chat_messages(id) ON DELETE CASCADE
               )"""
        )
    _TABLE_READY = True


def _index_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:200]


def _write_vec(message_id: int, blob: bytes) -> None:
    _ensure_table()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO chat_message_vec_local(message_id, embedding) VALUES(?, ?) "
            "ON CONFLICT(message_id) DO UPDATE SET embedding=excluded.embedding",
            (message_id, blob),
        )


def _index_one(message_id: int, text: str) -> bool:
    try:
        from agent import local_embedding as le
        if not le.available():
            return False
        blob = le.embed(_index_text(text))
        if not blob:
            return False
        _write_vec(message_id, blob)
        return True
    except Exception as e:  # noqa: BLE001
        logger.debug(f"会话记忆向量写入失败 {message_id}: {e}")
        return False


def index_message_async(message_id: Optional[int], role: str, content: str,
                        session_id: str = "") -> None:
    """消息入库后调用：后台写向量（几毫秒，不阻塞对话）。"""
    if not message_id or not is_enabled() or not _vec_enabled():
        return
    if role not in ("user", "assistant"):
        return
    if not content or len(content.strip()) < MIN_CONTENT_LEN:
        return
    if _is_test_session(session_id):
        return

    def _do():
        _index_one(int(message_id), content)

    try:
        threading.Thread(target=_do, daemon=True, name="sx-msg-vec").start()
    except Exception:  # noqa: BLE001
        pass


_BACKFILL_LOCK = threading.Lock()
_BACKFILL_RUNNING = False
_BACKFILL_LAST_TS = 0.0
_BACKFILL_MIN_INTERVAL_S = 300.0   # 同一进程内最多每 5 分钟尝试一次回填


def backfill_vectors(limit: int = 200) -> int:
    """给还没向量的历史消息补向量（同步执行，返回补了多少条）。

    首次使用时在后台跑一次即可；之后每条新消息都会增量写入。
    """
    if not is_enabled() or not _vec_enabled():
        return 0
    done = 0
    try:
        _ensure_table()
        flt, fparams = _real_session_sql()
        with get_db() as conn:
            rows = conn.execute(
                f"""SELECT m.id, m.role, m.content, m.session_id
                   FROM chat_messages m
                   LEFT JOIN chat_message_vec_local v ON v.message_id = m.id
                   WHERE v.message_id IS NULL AND m.role IN ('user','assistant'){flt}
                   ORDER BY m.id DESC LIMIT ?""",
                (*fparams, limit),
            ).fetchall()
        for r in rows:
            if _is_test_session(r["session_id"]):
                continue
            if len((r["content"] or "").strip()) < MIN_CONTENT_LEN:
                continue
            if _index_one(int(r["id"]), r["content"]):
                done += 1
    except Exception as e:  # noqa: BLE001
        logger.warning(f"会话记忆向量回填失败: {e}")
    return done


def backfill_async(limit: int = 200) -> None:
    """后台回填（同一时间只跑一个，且每 5 分钟最多尝试一次）。"""
    global _BACKFILL_RUNNING, _BACKFILL_LAST_TS
    if not is_enabled() or not _vec_enabled():
        return
    now = time.time()
    with _BACKFILL_LOCK:
        if _BACKFILL_RUNNING or (now - _BACKFILL_LAST_TS) < _BACKFILL_MIN_INTERVAL_S:
            return
        _BACKFILL_RUNNING = True
        _BACKFILL_LAST_TS = now

    def _do():
        global _BACKFILL_RUNNING
        try:
            n = backfill_vectors(limit)
            if n:
                logger.info(f"会话记忆向量回填 {n} 条")
        finally:
            with _BACKFILL_LOCK:
                _BACKFILL_RUNNING = False

    try:
        threading.Thread(target=_do, daemon=True, name="sx-msg-vec-backfill").start()
    except Exception:  # noqa: BLE001
        with _BACKFILL_LOCK:
            _BACKFILL_RUNNING = False


# ── 检索 ────────────────────────────────────────────────────────────────────
def _fetch_candidates(scan: int) -> List[Dict[str, Any]]:
    _ensure_table()
    flt, fparams = _real_session_sql()
    with get_db() as conn:
        rows = conn.execute(
            f"""SELECT m.id, m.session_id, m.role, m.content, m.meta, m.created_at, v.embedding
               FROM chat_messages m
               LEFT JOIN chat_message_vec_local v ON v.message_id = m.id
               WHERE m.role IN ('user','assistant'){flt}
               ORDER BY m.id DESC LIMIT ?""",
            (*fparams, scan),
        ).fetchall()
    return [dict(r) for r in rows]


def search(query: str, limit: int = DEFAULT_LIMIT, exclude_session: str = "",
           scan: int = SCAN_LIMIT) -> List[Dict[str, Any]]:
    """检索与 query 相关的历史消息。

    返回 [{id, session_id, role, snippet, created_at, when, score, kw_hits, sem}]
    （按相关度降序，最多 limit 条）。任何异常都返回空列表。
    """
    if not is_enabled():
        return []
    q = (query or "").strip()
    if len(q) < MIN_QUERY_LEN:
        return []
    if q in _TRIVIAL_QUERIES:
        return []
    terms = _terms(q)
    if not terms:
        return []
    t0 = time.time()
    try:
        rows = _fetch_candidates(scan)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"会话记忆检索失败: {e}")
        return []

    cands: List[Dict[str, Any]] = []
    for r in rows:
        if exclude_session and r["session_id"] == exclude_session:
            continue
        if _is_test_session(r["session_id"]):
            continue
        content = (r["content"] or "").strip()
        if len(content) < MIN_CONTENT_LEN:
            continue
        # 带 tool_calls 的是模型中间消息，不是给用户看的答复
        if r["role"] == "assistant" and '"tool_calls"' in (r["meta"] or ""):
            continue
        low = content.lower()
        hits = sum(1 for t in terms if t in low)
        if hits <= 0:
            # 关键词一个都没命中：只有语义路能救它
            kw_ok = False
        else:
            kw_ok = hits >= KW_MIN_HITS or len(terms) <= 2
        cands.append({"row": r, "hits": hits, "kw_ok": kw_ok, "content": content})
        if time.time() - t0 > TIME_BUDGET_S:
            break

    if not cands:
        return []

    # 语义分（可选）
    sem_map: Dict[int, float] = {}
    qvec = None
    if _vec_enabled():
        try:
            from agent import local_embedding as le
            qvec = le.embed(_index_text(q))
        except Exception:  # noqa: BLE001
            qvec = None
    if qvec:
        try:
            import numpy as np
            ids, mats = [], []
            for c in cands:
                blob = c["row"].get("embedding")
                if blob and len(blob) == len(qvec):
                    ids.append(c["row"]["id"])
                    mats.append(np.frombuffer(blob, dtype="<f4"))
            if mats:
                mat = np.vstack(mats)
                qv = np.frombuffer(qvec, dtype="<f4")
                sims = mat @ qv
                for i, mid in enumerate(ids):
                    sem_map[int(mid)] = float(sims[i])
        except Exception as e:  # noqa: BLE001
            logger.debug(f"会话记忆语义重排失败: {e}")
            sem_map = {}

    n_terms = max(len(terms), 1)
    out: List[Dict[str, Any]] = []
    for c in cands:
        r = c["row"]
        sem = sem_map.get(int(r["id"]), 0.0)
        kw = min(c["hits"], n_terms) / n_terms
        keep = c["kw_ok"] or sem >= SEM_MIN
        if not keep:
            continue
        score = 0.55 * max(sem, 0.0) + 0.45 * kw
        out.append({
            "id": int(r["id"]),
            "session_id": r["session_id"],
            "role": r["role"],
            "snippet": _snippet(c["content"]),
            "created_at": r["created_at"] or "",
            "when": human_time(r["created_at"] or ""),
            "score": round(score, 4),
            "kw_hits": c["hits"],
            "sem": round(sem, 4),
        })

    out.sort(key=lambda x: (-x["score"], -x["id"]))
    return out[:max(1, int(limit or DEFAULT_LIMIT))]


def format_history_block(query: str, exclude_session: str = "",
                         limit: int = DEFAULT_LIMIT) -> str:
    """给 system prompt 用的短块；没有相关内容返回空串。"""
    items = search(query, limit=limit, exclude_session=exclude_session)
    if not items:
        return ""
    lines = [
        "【以前的对话（跨会话长期记忆，仅供参考）】",
        "下面是用户在以前的会话里说过、或你以前回答过的、与本轮相关的片段（可能不完整）。",
        "用户问「上次说的那个」「我之前问过的」时用这些片段回答；",
        "片段与用户本轮说法冲突时以本轮为准；不要把片段里的旧时间当成现在。",
    ]
    total = sum(len(x) for x in lines)
    for it in items:
        who = "用户" if it["role"] == "user" else "你"
        line = f"- {it['when']} {who}：{it['snippet']}"
        if total + len(line) > BLOCK_MAX_CHARS:
            break
        lines.append(line)
        total += len(line)
    if len(lines) <= 4:
        return ""
    return "\n".join(lines)


def stats() -> Dict[str, Any]:
    """给报告/巡检用的状态。"""
    out = {"enabled": is_enabled(), "vec_enabled": _vec_enabled(),
           "messages": 0, "indexed": 0, "scan_limit": SCAN_LIMIT}
    try:
        _ensure_table()
        with get_db() as conn:
            out["messages"] = int(conn.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE role IN ('user','assistant')"
            ).fetchone()[0])
            try:
                out["indexed"] = int(conn.execute(
                    "SELECT COUNT(*) FROM chat_message_vec_local").fetchone()[0])
            except Exception:  # noqa: BLE001
                out["indexed"] = 0
    except Exception as e:  # noqa: BLE001
        logger.debug(f"会话记忆状态读取失败: {e}")
    return out

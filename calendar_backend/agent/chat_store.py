"""agent/chat_store.py —— 会话历史持久化层（SQLite）。

DB 是会话历史的真相源；agent.py 的内存 `_SESSIONS` 只是冷启动后从这里懒加载的缓存。
桌宠与智能助手共用同一个 session_id，因此两边看到同一份历史。

单用户桌面应用，user_id 固定 'default'（与会话表不分区，保持简单）。
"""
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from loguru import logger

from db import get_db

MAX_SESSIONS = 100               # 总会话上限，超最旧自动删
MAX_MESSAGES_PER_SESSION = 500   # 单会话持久化上限（LLM 上下文只取最近 40，这里存更多供 UI 回看）
TITLE_MAX = 20                   # 自动标题取首条用户消息前 N 字


def _gen_id() -> str:
    return "sess_" + uuid.uuid4().hex[:12]


def _now() -> str:
    # 与 db.py 默认值保持同一时区语义（localtime 字符串），用 Python 生成便于手动 touch
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_meta(raw: str) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


# ── 会话元信息 ────────────────────────────────────────────────────────

def session_exists(session_id: str) -> bool:
    if not session_id:
        return False
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM chat_sessions WHERE id = ? LIMIT 1", (session_id,)
            ).fetchone()
            return row is not None
    except Exception as e:
        logger.warning(f"chat_store session_exists 失败: {e}")
        return False


def count_sessions() -> int:
    try:
        with get_db() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM chat_sessions").fetchone()
            return int(row["c"]) if row else 0
    except Exception:
        return 0


def list_sessions() -> List[Dict[str, Any]]:
    """全部会话，按最近消息倒序（无消息的按更新时间倒序）。

    存储异常必须向上抛出：空列表会让前端误认为所有会话已被删除，
    并可能清空当前可见历史。路由将其转换为明确的错误响应。
    """
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, title, created_at, updated_at, last_message_at
               FROM chat_sessions
               ORDER BY last_message_at DESC NULLS LAST, updated_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at, last_message_at "
                "FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row else None
    except Exception:
        return None


def _trim_old_sessions(conn) -> None:
    """总会话超上限时删最旧的，留出新会话的位子。"""
    try:
        cnt = int(conn.execute("SELECT COUNT(*) AS c FROM chat_sessions").fetchone()["c"])
        excess = cnt - (MAX_SESSIONS - 1)
        if excess <= 0:
            return
        rows = conn.execute(
            "SELECT id FROM chat_sessions ORDER BY last_message_at ASC NULLS FIRST, "
            "updated_at ASC LIMIT ?", (excess,)
        ).fetchall()
        ids = [r["id"] for r in rows]
        if not ids:
            return
        conn.executemany("DELETE FROM chat_messages WHERE session_id = ?", [(i,) for i in ids])
        conn.executemany("DELETE FROM chat_sessions WHERE id = ?", [(i,) for i in ids])
        logger.info(f"会话数超上限，已删除最旧 {len(ids)} 个会话")
    except Exception as e:
        logger.warning(f"_trim_old_sessions 失败: {e}")


def create_session(session_id: Optional[str] = None, title: Optional[str] = None) -> str:
    """新建会话，返回 id。session_id 不传则生成。超上限先删最旧。

    失败必须上抛；返回一个未落库的 SID 会让调用方误以为创建成功。
    """
    sid = session_id or _gen_id()
    with get_db() as conn:
        _trim_old_sessions(conn)
        now = _now()
        conn.execute(
            "INSERT OR IGNORE INTO chat_sessions (id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (sid, (title or "新对话")[:TITLE_MAX] or "新对话", now, now),
        )
    return sid


def ensure_session(session_id: str, title_hint: Optional[str] = None) -> None:
    """会话不存在则创建（懒创建）。title_hint 通常是首条用户消息。"""
    if not session_id or session_exists(session_id):
        return
    create_session(session_id, title_hint)


def delete_session(session_id: str) -> bool:
    if not session_id:
        return False
    # 数据库异常必须上抛：路由不能把“未删除”返回成成功，
    # 否则前端会移除仍存在的会话和本地可见历史。
    with get_db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
        cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0


def rename_session(session_id: str, title: str) -> bool:
    if not session_id:
        return False
    try:
        with get_db() as conn:
            cur = conn.execute(
                "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
                ((title or "新对话")[:TITLE_MAX] or "新对话", _now(), session_id),
            )
            return cur.rowcount > 0
    except Exception as e:
        logger.warning(f"rename_session 失败: {e}")
        return False


def touch_session(session_id: str) -> None:
    if not session_id:
        return
    try:
        with get_db() as conn:
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ?, last_message_at = ? WHERE id = ?",
                (_now(), _now(), session_id),
            )
    except Exception:
        pass


# ── 消息 ──────────────────────────────────────────────────────────────

def _build_meta(msg: Dict[str, Any]) -> str:
    extra = {k: v for k, v in msg.items() if k not in ("role", "content")}
    try:
        return json.dumps(extra, ensure_ascii=False)
    except Exception:
        return "{}"


def _trim_old_messages(conn, session_id: str) -> None:
    """单会话消息超上限时删最旧的（整段旧交换，不影响最近 40 上下文）。"""
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM chat_messages WHERE session_id = ?", (session_id,)
        ).fetchone()
        cnt = int(row["c"]) if row else 0
        excess = cnt - MAX_MESSAGES_PER_SESSION
        if excess <= 0:
            return
        conn.execute(
            "DELETE FROM chat_messages WHERE session_id = ? AND id IN ("
            "SELECT id FROM chat_messages WHERE session_id = ? ORDER BY id ASC LIMIT ?)",
            (session_id, session_id, excess),
        )
    except Exception as e:
        logger.warning(f"_trim_old_messages 失败: {e}")


def append_message(session_id: str, msg: Dict[str, Any]) -> bool:
    """追加一条消息并写穿 DB。msg 形如 {role, content, ...extra}。"""
    if not session_id or not msg:
        return False
    role = msg.get("role", "user")
    content = msg.get("content", "")
    # 懒创建会话：首条用户消息用来生成标题
    title_hint = content if role == "user" else None
    try:
        with get_db() as conn:
            now = _now()
            # 会话懒创建放在同一事务里：原先 ensure_session() 会先开连接查存在性、
            # 再开一个连接建会话，最后这里再开第三个连接，一轮工具调用下来
            # 光建连就有几十次。这里改成一次连接内完成，语义保持不变。
            exists = conn.execute(
                "SELECT 1 FROM chat_sessions WHERE id = ? LIMIT 1", (session_id,)
            ).fetchone()
            if not exists:
                _trim_old_sessions(conn)   # 与 create_session 一致：先淘汰最旧再建新
                conn.execute(
                    "INSERT OR IGNORE INTO chat_sessions (id, title, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (session_id, (title_hint or "新对话")[:TITLE_MAX] or "新对话", now, now),
                )
            conn.execute(
                "INSERT INTO chat_messages (session_id, role, content, meta, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, role, content, _build_meta(msg), now),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ?, last_message_at = ? WHERE id = ?",
                (now, now, session_id),
            )
            # 首条用户消息 → 若标题仍是默认「新对话」，用它做标题
            if role == "user":
                conn.execute(
                    "UPDATE chat_sessions SET title = ? WHERE id = ? AND title = '新对话'",
                    ((content or "新对话")[:TITLE_MAX] or "新对话", session_id),
                )
            _trim_old_messages(conn, session_id)
        return True
    except Exception as e:
        logger.warning(f"append_message 失败: {e}")
        return False


def get_messages(session_id: str) -> List[Dict[str, Any]]:
    """取可展示的聊天消息（按时间正序），meta 字段展开。供前端 UI 渲染。

    注意：这里不能把 tool 结果和只有 tool_calls 的空 assistant 中间消息返回给界面。
    它们是给 LLM 重建上下文用的（见 load_history），直接显示会把大段原始 JSON
    当成聊天气泡，还会产生空气泡。UI 只展示用户消息和最终的非空助手回复。
    """
    if not session_id:
        return []
    # 存储异常不能伪装成“空历史”，否则前端会清空仍可见的消息。
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, session_id, role, content, meta, created_at "
            "FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            if r["role"] not in ("user", "assistant"):
                continue
            if r["role"] == "assistant":
                if not (r["content"] or "").strip():
                    continue
                # 带 tool_calls 的是模型上下文里的中间消息，不是给用户的最终答复。
                # 即使模型把控制 chunk 误写进 content，也不能作为独立气泡展示；
                # 原始行和 meta 仍保留，load_history 可继续用于多轮工具上下文。
                meta = _parse_meta(r["meta"])
                if meta.get("tool_calls"):
                    continue
            d = {"id": r["id"], "role": r["role"], "text": r["content"],
                 "created_at": r["created_at"]}
            d.update(_parse_meta(r["meta"]))
            out.append(d)
        return out


def load_history(session_id: str, limit: int = 40) -> List[Dict[str, Any]]:
    """取最近 limit 条消息，还原成 OpenAI 格式（含 tool_calls/tool_call_id/name），
    供 agent 重建 LLM 上下文。后端重启后靠它从 DB 恢复语境。"""
    if not session_id:
        return []
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT role, content, meta FROM chat_messages WHERE session_id = ? "
                "ORDER BY id DESC LIMIT ?", (session_id, limit),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in reversed(rows):
            d = {"role": r["role"], "content": r["content"]}
            d.update(_parse_meta(r["meta"]))
            out.append(d)
        return out
    except Exception as e:
        logger.warning(f"load_history 失败: {e}")
        return []


def clear_messages(session_id: str) -> bool:
    """清空某会话消息但保留会话行（agentReset 兼容语义）。"""
    if not session_id:
        return False
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
            conn.execute(
                "UPDATE chat_sessions SET last_message_at = NULL, updated_at = ? WHERE id = ?",
                (_now(), session_id),
            )
        return True
    except Exception as e:
        logger.warning(f"clear_messages 失败: {e}")
        return False

"""Phase 4: 工作流录制与回放 — 存储层

对标 Opensky workflow recording。独立 SQLite 文件，不影响 calendar.db。
两条表：workflows（元信息）+ workflow_steps（操作序列）。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

# 和 calendar.db 分开，避免工作流操作锁住主业务 DB
_WORKFLOW_DB_PATH = Path(os.getenv(
    "WORKFLOW_DB_PATH",
    Path(__file__).parent / "workflows.db"
))

_DDL = """
CREATE TABLE IF NOT EXISTS workflows (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL,
    description  TEXT    DEFAULT '',
    created_at   TEXT    DEFAULT (datetime('now','localtime')),
    updated_at   TEXT    DEFAULT (datetime('now','localtime')),
    step_count   INTEGER DEFAULT 0,
    duration_ms  INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_workflows_created ON workflows(created_at);

CREATE TABLE IF NOT EXISTS workflow_steps (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id  INTEGER NOT NULL,
    step_index   INTEGER NOT NULL,
    action       TEXT    NOT NULL,            -- click_control / list_controls / type / scroll
    params       TEXT    NOT NULL,            -- JSON: {"control_id":3, "name_contains":"保存"}
    delay_ms     INTEGER DEFAULT 0,           -- 距上一步的间隔（回放用）
    window_title TEXT    DEFAULT '',          -- 录制时的前台窗口标题（匹配上下文）
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_steps_wf ON workflow_steps(workflow_id, step_index);

-- sqlite-vec 向量表（用户说"打开微信" → 搜 name+description 向量）
CREATE TABLE IF NOT EXISTS workflow_vec (
    workflow_id INTEGER PRIMARY KEY,
    embedding   BLOB,                        -- 2048*4=8192 bytes float32 LE
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
);
"""

_lock = threading.Lock()


@contextmanager
def _conn():
    with _lock:
        conn = sqlite3.connect(str(_WORKFLOW_DB_PATH), timeout=5,
                               isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
        finally:
            conn.close()


def init_db() -> None:
    """首次调用时建表（幂等）。"""
    _WORKFLOW_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as conn:
        conn.executescript(_DDL)
        # 加载 sqlite-vec 扩展（workflows.db 独立文件，每连接需 load）
        try:
            import sqlite_vec  # type: ignore
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
        except Exception as _e:
            logger.debug(f"workflow sqlite-vec 未就绪: {_e}")
    logger.info(f"workflow db 就绪: {_WORKFLOW_DB_PATH}")


# 模块首次 import 时自动建表，避免 replayer/recorder 先调用时表不存在
try:
    init_db()
except Exception as _e:
    logger.warning(f"workflow init_db 延迟：{_e}")


# ── CRUD ──────────────────────────────────────────

def create_workflow(name: str, description: str = "") -> int:
    """新建工作流，返回 id。"""
    init_db()
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO workflows (name, description) VALUES (?, ?)",
            (name[:80], description[:200])
        )
        return cur.lastrowid


def add_step(workflow_id: int, step_index: int, action: str,
             params: Dict[str, Any], delay_ms: int = 0,
             window_title: str = "") -> None:
    """追加一个步骤（录制时用）。"""
    with _conn() as conn:
        conn.execute(
            """INSERT INTO workflow_steps
               (workflow_id, step_index, action, params, delay_ms, window_title)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (workflow_id, step_index, action,
             json.dumps(params, ensure_ascii=False, default=str),
             max(0, int(delay_ms)), window_title[:200])
        )
        _update_summary(conn, workflow_id)


def _update_summary(conn: sqlite3.Connection, workflow_id: int) -> None:
    cur = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(delay_ms),0) FROM workflow_steps WHERE workflow_id=?",
        (workflow_id,)
    )
    count, duration = cur.fetchone()
    conn.execute(
        "UPDATE workflows SET step_count=?, duration_ms=?, updated_at=datetime('now','localtime') WHERE id=?",
        (count, duration, workflow_id)
    )


def delete_workflow(workflow_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM workflows WHERE id=?", (workflow_id,))
        conn.execute("DELETE FROM workflow_steps WHERE workflow_id=?", (workflow_id,))
        return cur.rowcount > 0


def list_workflows(limit: int = 50) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT id, name, description, created_at, updated_at, step_count, duration_ms
               FROM workflows ORDER BY updated_at DESC LIMIT ?""",
            (limit,)
        ).fetchall()
    cols = ("id", "name", "description", "created_at", "updated_at", "step_count", "duration_ms")
    return [dict(zip(cols, r)) for r in rows]


def get_workflow(workflow_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        cur = conn.execute(
            """SELECT id, name, description, created_at, updated_at, step_count, duration_ms
               FROM workflows WHERE id=?""", (workflow_id,)
        )
        meta = cur.fetchone()
        if not meta:
            return None
        steps = conn.execute(
            """SELECT step_index, action, params, delay_ms, window_title
               FROM workflow_steps WHERE workflow_id=? ORDER BY step_index ASC""",
            (workflow_id,)
        ).fetchall()
    meta_cols = ("id", "name", "description", "created_at", "updated_at", "step_count", "duration_ms")
    step_cols = ("step_index", "action", "params", "delay_ms", "window_title")
    steps_parsed = []
    for s in steps:
        d = dict(zip(step_cols, s))
        try:
            d["params"] = json.loads(d["params"])
        except Exception:
            d["params"] = {}
        steps_parsed.append(d)
    result = dict(zip(meta_cols, meta))
    result["steps"] = steps_parsed
    return result


def export_json(workflow_id: int) -> Optional[str]:
    wf = get_workflow(workflow_id)
    if not wf:
        return None
    return json.dumps(wf, ensure_ascii=False, indent=2)


def import_json(text: str, name: Optional[str] = None) -> Optional[int]:
    try:
        wf = json.loads(text)
    except Exception:
        return None
    steps = wf.get("steps", [])
    if not steps:
        return None
    wf_name = name or wf.get("name") or f"导入-{int(time.time())}"
    wid = create_workflow(wf_name, wf.get("description", ""))
    with _conn() as conn:
        for s in steps:
            conn.execute(
                """INSERT INTO workflow_steps
                   (workflow_id, step_index, action, params, delay_ms, window_title)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (wid, s.get("step_index", 0), s.get("action", ""),
                 json.dumps(s.get("params", {}), ensure_ascii=False, default=str),
                 s.get("delay_ms", 0), s.get("window_title", ""))
            )
        _update_summary(conn, wid)
    return wid


# ════════════════════════════════════════════════════════════════
# 向量搜索（sqlite-vec cosine）
# ════════════════════════════════════════════════════════════════

def _load_vec(conn: sqlite3.Connection) -> bool:
    """每连接加载 sqlite-vec 扩展（workflows.db 独立文件）。"""
    try:
        import sqlite_vec  # type: ignore
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        return True
    except Exception:
        return False


def embed_workflow(workflow_id: int) -> bool:
    """为指定 workflow 生成并存储 embedding（name + description）。"""
    try:
        from agent.embedding import embed as _embed
    except Exception:
        return False

    with _conn() as conn:
        row = conn.execute("SELECT name, description FROM workflows WHERE id=?",
                           (workflow_id,)).fetchone()
        if not row:
            return False
        text = f"{row[0]} {row[1]}".strip()
        if not text:
            return False
        q_blob = _embed(text, timeout=8.0)
        if not q_blob:
            return False
        _load_vec(conn)
        conn.execute(
            """INSERT INTO workflow_vec(workflow_id, embedding) VALUES(?, ?)
               ON CONFLICT(workflow_id) DO UPDATE SET embedding=excluded.embedding""",
            (workflow_id, q_blob),
        )
    return True


def search_workflow(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    """向量语义搜索 workflow。失败降级 LIKE。"""
    try:
        from agent.embedding import embed as _embed
        q_blob = _embed(query, use_cache=False, timeout=5.0)
        if not q_blob:
            raise RuntimeError("embed failed")
    except Exception:
        # 降级：LIKE 搜索
        with _conn() as conn:
            rows = conn.execute(
                """SELECT id, name, description, step_count, duration_ms,
                          1.0 AS score, 0.0 AS cosine_dist
                   FROM workflows WHERE name LIKE ? OR description LIKE ?
                   ORDER BY updated_at DESC LIMIT ?""",
                (f"%{query}%", f"%{query}%", limit),
            ).fetchall()
            cols = ("id", "name", "description", "step_count", "duration_ms",
                    "score", "cosine_dist")
            return [dict(zip(cols, r)) for r in rows]

    with _conn() as conn:
        _load_vec(conn)
        rows = conn.execute(
            """SELECT w.id, w.name, w.description, w.step_count, w.duration_ms,
                      1.0 - vec_distance_cosine(v.embedding, ?)/2.0 AS score,
                      vec_distance_cosine(v.embedding, ?) AS cosine_dist
               FROM workflow_vec v
               JOIN workflows w ON w.id = v.workflow_id
               ORDER BY cosine_dist ASC LIMIT ?""",
            (q_blob, q_blob, limit),
        ).fetchall()
    cols = ("id", "name", "description", "step_count", "duration_ms", "score", "cosine_dist")
    return [dict(zip(cols, r)) for r in rows]


def embed_all_workflows() -> int:
    """迁移：为所有现有 workflow 生成 embedding。返回成功数。"""
    n = 0
    with _conn() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM workflows").fetchall()]
    for wid in ids:
        if embed_workflow(wid):
            n += 1
    if n:
        logger.info(f"workflow 向量迁移完成: {n}/{len(ids)}")
    return n

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from loguru import logger

DB_PATH = Path(os.getenv("DB_PATH", Path(__file__).parent / "calendar.db"))

_DDL = """
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    DEFAULT '',
    event_date  TEXT    NOT NULL,
    event_time  TEXT    NOT NULL,
    category    TEXT    DEFAULT 'default',
    reminder    INTEGER DEFAULT 1,
    reminded    INTEGER DEFAULT 0,
    created_at  TEXT    DEFAULT (datetime('now','localtime')),
    updated_at  TEXT    DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_event_date
    ON events(event_date);
CREATE INDEX IF NOT EXISTS idx_reminder_scan
    ON events(reminder, reminded, event_date, event_time);

-- Day4: 车站/城市表（供前端下拉选择 + 后端查电报码/地铁线路）
CREATE TABLE IF NOT EXISTS stations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    city         TEXT    NOT NULL,              -- 所属城市（如"北京"）
    station_name TEXT    NOT NULL,              -- 站名（如"北京南"）
    station_code TEXT    DEFAULT '',            -- 12306 电报码（如"VNP"），地铁站为空
    station_type TEXT    DEFAULT 'train',       -- 'train' | 'metro' | 'airport'
    metro_lines  TEXT    DEFAULT '[]',          -- JSON: 地铁线路列表 [{"line":"1号线","color":"#c23a30"}]
    is_transfer  INTEGER DEFAULT 0,             -- 是否换乘站
    transfer_to  TEXT    DEFAULT '[]',          -- JSON: 可换乘线路名列表
    priority     INTEGER DEFAULT 0,             -- 排序优先级（主要城市 > 普通）
    country      TEXT    DEFAULT '中国'          -- 所属国家（中国 / 老挝 / 日本 …），供国家→城市→站点三级筛选
);
CREATE INDEX IF NOT EXISTS idx_station_city
    ON stations(city, station_type);
CREATE INDEX IF NOT EXISTS idx_station_code
    ON stations(station_code);
-- 注：idx_station_country 在 init_db() 迁移后单独创建（旧库先补 country 列）

-- 车站/机场数据的刷新时间戳（供每日自动更新判断）
CREATE TABLE IF NOT EXISTS app_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT
);

-- 参赛成果量化：语音请求指标（每次识别写入一条）
CREATE TABLE IF NOT EXISTS voice_metrics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT    DEFAULT (datetime('now','localtime')),
    kind        TEXT    DEFAULT 'recognize',   -- recognize | trip
    intent      TEXT,                          -- add/query/delete/update/trip
    action      TEXT,                          -- 前端动作类型
    method      TEXT,                          -- llm | rule
    confidence  REAL,
    latency_ms  INTEGER DEFAULT 0,
    success     INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_voice_metrics_time
    ON voice_metrics(created_at);

-- 用户长期记忆：跨会话持久化用户偏好/常去地点/常用路线等，agent 可 remember/recall
CREATE TABLE IF NOT EXISTS user_memory (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT    NOT NULL DEFAULT 'default',
    category    TEXT    NOT NULL DEFAULT 'other',   -- preference/location/route/person/other
    key         TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    created_at  TEXT    DEFAULT (datetime('now','localtime')),
    updated_at  TEXT    DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_memory_user ON user_memory(user_id, category);
CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_uniq ON user_memory(user_id, category, key);

-- FTS5 全文搜索：recall(query=...) 用语义关键词匹配代替 LIKE '%...%'
CREATE VIRTUAL TABLE IF NOT EXISTS user_memory_fts
    USING fts5(key, value, category, content=user_memory, content_rowid=id);

-- sqlite-vec 向量记忆：语义相似度召回（解决 FTS5 "窗户"→"靠窗" 做不到的问题）
-- embedding-3 返回 1024 维 float32，存 BLOB（sqlite-vec 自动识别）
CREATE TABLE IF NOT EXISTS user_memory_vec (
    memory_id   INTEGER PRIMARY KEY,
    embedding   BLOB,                        -- 1024*4=4096 bytes float32 LE
    FOREIGN KEY (memory_id) REFERENCES user_memory(id) ON DELETE CASCADE
);

-- 本地语义向量（BGE-small-zh-v1.5，512 维，ONNX int8 量化）：
-- 云端 embedding 欠费/断网时的零密钥兜底。与云端表分开存，避免两种维度混在同一张表
-- （sqlite-vec 要求比较双方维度一致，混存会让整条查询报错并被静默降级掉）。
CREATE TABLE IF NOT EXISTS user_memory_vec_local (
    memory_id   INTEGER PRIMARY KEY,
    embedding   BLOB,                        -- 512*4=2048 bytes float32 LE
    FOREIGN KEY (memory_id) REFERENCES user_memory(id) ON DELETE CASCADE
);

-- 智能助手会话历史持久化（跨重启不丢，桌宠/助手共用同一 session_id）
CREATE TABLE IF NOT EXISTS chat_sessions (
    id              TEXT PRIMARY KEY,                         -- session_id（前端/后端生成）
    title           TEXT NOT NULL DEFAULT '新对话',
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    updated_at      TEXT DEFAULT (datetime('now','localtime')),
    last_message_at TEXT                                       -- 最近一条消息时间，列表排序用
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_time
    ON chat_sessions(last_message_at, updated_at);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,                                 -- user | assistant | tool
    content     TEXT NOT NULL DEFAULT '',
    meta        TEXT NOT NULL DEFAULT '{}',                    -- JSON：tool_calls/tool_call_id/name/steps 等额外字段
    created_at  TEXT DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session
    ON chat_messages(session_id, id);

-- 会话长期记忆的本地语义向量（2026-12-29 新增，配合 agent/session_memory.py）
-- 让助手能回忆「上次我们聊的那个…」：消息入库时后台写向量，查询时只 embedding 一次。
-- 与 user_memory_vec_local 分开存，避免两种语义混在一张表里。
CREATE TABLE IF NOT EXISTS chat_message_vec_local (
    message_id  INTEGER PRIMARY KEY,
    embedding   BLOB,                          -- 512*4=2048 bytes float32 LE
    FOREIGN KEY (message_id) REFERENCES chat_messages(id) ON DELETE CASCADE
);
"""

def init_db():
    with get_db() as conn:
        # journal_mode=WAL 是数据库级持久化设置，只需在此设一次；
        # 若放在 get_db() 里每连接都设，会反复抢写锁，高并发下可能阻塞。
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_DDL)
        # sqlite-vec：加载扩展（向量记忆用）
        _try_load_vec(conn)
        # 兼容旧库：为已存在的 stations 表补 country 列（旧版本没有该字段）
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(stations)").fetchall()}
        if cols and "country" not in cols:
            conn.execute("ALTER TABLE stations ADD COLUMN country TEXT DEFAULT '中国'")
            logger.info("已为 stations 表迁移新增 country 列，旧数据默认归属「中国」")
        # country 列此时一定存在（新库建表即有 / 旧库刚迁移），再建索引
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_station_country ON stations(country, station_type)"
        )
        # FTS5 触发器：同步 user_memory → user_memory_fts
        _ensure_fts_triggers(conn)
        # 迁移：已有记忆补向量（sqlite-vec 表可能刚建）
        _maybe_migrate_vec(conn)
    logger.info(f"数据库初始化完成: {DB_PATH}")


def _try_load_vec(conn: sqlite3.Connection, log: bool = True) -> bool:
    """尝试加载 sqlite-vec 扩展，失败不影响主流程（调用方可用 numpy 余弦兜底）。

    返回 True 表示本连接已能调用 vec_distance_cosine；False 表示扩展缺失/加载失败。
    log=False 时不写日志（状态查询等高频调用方用，避免每次请求刷一条日志）。
    """
    try:
        import sqlite_vec  # type: ignore
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        # 验证 vec_distance_L2 可用（embedding-3 是 2048 维，2048*4=8192 bytes）
        conn.execute("SELECT vec_distance_L2(?, ?)", (b"0" * 8192, b"0" * 8192))
        if log:
            logger.info("sqlite-vec 扩展加载成功")
        return True
    except Exception as e:  # noqa: BLE001
        if log:
            logger.warning(f"sqlite-vec 不可用（向量记忆降级为 FTS5）: {e}")
        return False


def vec_available() -> bool:
    """探测当前环境能否加载 sqlite-vec 扩展（记忆召回在缺失时自动走 numpy 余弦）。"""
    conn = None
    try:
        conn = sqlite3.connect(":memory:")
        return _try_load_vec(conn, log=False)
    except Exception:  # noqa: BLE001
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def _ensure_fts_triggers(conn: sqlite3.Connection) -> None:
    """确保 FTS5 触发器存在（INSERT/UPDATE/DELETE user_memory 时同步到 fts 表）。"""
    # 先查有没有
    cur = conn.execute("SELECT name FROM sqlite_master WHERE name='trg_ai_fts_insert'")
    if cur.fetchone():
        return
    # INSERT
    conn.execute("""
        CREATE TRIGGER trg_ai_fts_insert AFTER INSERT ON user_memory BEGIN
            INSERT INTO user_memory_fts(rowid, key, value, category)
            VALUES (new.id, new.key, new.value, new.category);
        END
    """)
    # UPDATE
    conn.execute("""
        CREATE TRIGGER trg_ai_fts_delete AFTER DELETE ON user_memory BEGIN
            INSERT INTO user_memory_fts(user_memory_fts, rowid, key, value, category)
            VALUES('delete', old.id, old.key, old.value, old.category);
        END
    """)
    conn.execute("""
        CREATE TRIGGER trg_ai_fts_update AFTER UPDATE ON user_memory BEGIN
            INSERT INTO user_memory_fts(user_memory_fts, rowid, key, value, category)
            VALUES('delete', old.id, old.key, old.value, old.category);
            INSERT INTO user_memory_fts(rowid, key, value, category)
            VALUES (new.id, new.key, new.value, new.category);
        END
    """)
    logger.info("FTS5 同步触发器已创建")


def _maybe_migrate_vec(conn: sqlite3.Connection) -> None:
    """已有记忆若没向量，后台异步补（不阻塞启动）。

    已手动迁移过的场景可注释掉，避免启动时调 embedding API 阻塞。
    """
    import os
    # 生产环境跳过自动迁移，手动迁移更可控
    if os.getenv("DB_PATH", "").lower().find("shengying") >= 0:
        return
    try:
        cur = conn.execute("""
            SELECT m.id, m.key || '=' || m.value AS text
            FROM user_memory m
            LEFT JOIN user_memory_vec v ON v.memory_id = m.id
            WHERE v.memory_id IS NULL
        """)
        missing = cur.fetchall()
        if not missing:
            return
        def _do_migrate():
            try:
                from agent.embedding import embed_batch
                logger.info(f"向量迁移: {len(missing)} 条记忆待补向量")
                texts = [r["text"] for r in missing]
                blobs = embed_batch(texts)
                with get_db() as conn2:
                    for row, blob in zip(missing, blobs):
                        if blob:
                            conn2.execute(
                                "INSERT INTO user_memory_vec(memory_id, embedding) VALUES(?, ?)",
                                (row["id"], blob),
                            )
                ok = sum(1 for b in blobs if b)
                logger.info(f"向量迁移完成: {ok}/{len(missing)} 条补成功")
            except Exception as e:  # noqa: BLE001
                logger.warning(f"向量迁移失败: {e}")
        import threading
        threading.Thread(target=_do_migrate, daemon=True).start()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"vec 迁移跳过: {e}")

@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    # foreign_keys 是非持久化的，必须每连接开启；WAL 已在 init_db() 设过一次（持久化）。
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"数据库操作失败，已回滚: {e}")
        raise
    finally:
        conn.close()

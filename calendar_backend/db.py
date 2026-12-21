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
"""

def init_db():
    with get_db() as conn:
        # journal_mode=WAL 是数据库级持久化设置，只需在此设一次；
        # 若放在 get_db() 里每连接都设，会反复抢写锁，高并发下可能阻塞。
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_DDL)
        # 兼容旧库：为已存在的 stations 表补 country 列（旧版本没有该字段）
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(stations)").fetchall()}
        if cols and "country" not in cols:
            conn.execute("ALTER TABLE stations ADD COLUMN country TEXT DEFAULT '中国'")
            logger.info("已为 stations 表迁移新增 country 列，旧数据默认归属「中国」")
        # country 列此时一定存在（新库建表即有 / 旧库刚迁移），再建索引
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_station_country ON stations(country, station_type)"
        )
    logger.info(f"数据库初始化完成: {DB_PATH}")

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

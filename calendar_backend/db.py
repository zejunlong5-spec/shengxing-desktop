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
    station_type TEXT    DEFAULT 'train',       -- 'train' | 'metro'
    metro_lines  TEXT    DEFAULT '[]',          -- JSON: 地铁线路列表 [{"line":"1号线","color":"#c23a30"}]
    is_transfer  INTEGER DEFAULT 0,             -- 是否换乘站
    transfer_to  TEXT    DEFAULT '[]',          -- JSON: 可换乘线路名列表
    priority     INTEGER DEFAULT 0              -- 排序优先级（主要城市 > 普通）
);
CREATE INDEX IF NOT EXISTS idx_station_city
    ON stations(city, station_type);
CREATE INDEX IF NOT EXISTS idx_station_code
    ON stations(station_code);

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
"""

def init_db():
    with get_db() as conn:
        conn.executescript(_DDL)
    logger.info(f"数据库初始化完成: {DB_PATH}")

@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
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

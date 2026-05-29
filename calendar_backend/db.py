import sqlite3
from contextlib import contextmanager
from pathlib import Path
from loguru import logger

DB_PATH = Path(__file__).parent / "calendar.db"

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

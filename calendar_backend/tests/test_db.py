"""db 层测试：建表、提交/回滚、外键级联、隔离性。"""
from db import get_db, DB_PATH


def test_db_path_is_isolated_not_production():
    """防线：测试库路径必须与生产库不同。"""
    assert "shengxing_test" in str(DB_PATH).lower()
    assert "calendar.db" not in str(DB_PATH).lower() or "shengxing_test" in str(DB_PATH).lower()


def test_init_db_creates_core_tables():
    with get_db() as conn:
        tables = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    for expected in ("events", "stations", "chat_sessions", "chat_messages", "user_memory"):
        assert expected in tables, f"缺表: {expected}"


def test_get_db_commits_on_success():
    with get_db() as conn:
        conn.execute(
            "INSERT INTO events(title, event_date, event_time) VALUES (?,?,?)",
            ("提交测试", "2026-01-01", "09:00"),
        )
    with get_db() as conn:
        row = conn.execute(
            "SELECT title FROM events WHERE title='提交测试'"
        ).fetchone()
    assert row is not None
    assert row["title"] == "提交测试"


def test_get_db_rolls_back_on_error():
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO events(title, event_date, event_time) VALUES (?,?,?)",
                ("回滚测试", "2026-01-01", "09:00"),
            )
            raise RuntimeError("模拟异常")
    except RuntimeError:
        pass
    with get_db() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM events WHERE title='回滚测试'"
        ).fetchone()["c"]
    assert n == 0, "异常后数据未回滚"


def test_memory_crud_scope_and_forget():
    from agent.memory import remember, recall, list_memory, forget, format_for_prompt
    assert remember("preference", "验收座位", "靠窗") is True
    assert remember("route", "验收座位", "不应误删其他分类") is True
    assert recall(category="preference", key="验收座位")[0]["value"] == "靠窗"
    assert "验收座位：靠窗" in format_for_prompt()

    assert forget("preference", "验收座位") == 1
    assert recall(category="preference", key="验收座位") == []
    assert recall(category="route", key="验收座位")[0]["value"] == "不应误删其他分类"
    assert forget("preference", "验收座位") == 0
    assert forget("route", "验收座位") == 1
    assert list_memory() == []


def test_foreign_key_cascade_deletes_messages():
    """PRAGMA foreign_keys=ON 必须每连接生效：删会话级联删消息。"""
    with get_db() as conn:
        conn.execute(
            "INSERT INTO chat_sessions(id, title) VALUES (?,?)", ("casc_s1", "x")
        )
        conn.execute(
            "INSERT INTO chat_messages(session_id, role, content) VALUES (?,?,?)",
            ("casc_s1", "user", "hi"),
        )
    with get_db() as conn:
        conn.execute("DELETE FROM chat_sessions WHERE id='casc_s1'")
    with get_db() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM chat_messages WHERE session_id='casc_s1'"
        ).fetchone()["c"]
    assert n == 0, "外键级联未生效（foreign_keys 可能没开）"

"""测试公共夹具。

关键设计：
- 在「任何 import db 之前」把 DB_PATH 指向临时测试库，确保测试绝不碰
  生产 calendar.db（db.DB_PATH 在模块加载时一次性读取环境变量）。
- 每个测试前清空相关表 + agent 内存缓存，保证用例间隔离。
- routes 测试单独构造 FastAPI 挂载被测 router，避免 import main 触发
  lifespan 启动 Vosk/提醒轮询等重服务。
"""
import os
import tempfile

# ⚠ 必须位于本文件所有业务 import 之前——db 模块加载时就读取 DB_PATH。
os.environ.setdefault(
    "DB_PATH", os.path.join(tempfile.gettempdir(), "shengxing_test.db")
)

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import db as _db

# 测试涉及的表（每个用例前清空，保证隔离）
_TABLES_TO_CLEAN = (
    "chat_messages", "chat_sessions", "user_memory",
    "events", "voice_metrics",
)


@pytest.fixture(scope="session", autouse=True)
def _init_test_db():
    """会话级：建一次表结构（幂等）。"""
    _db.init_db()
    yield


@pytest.fixture(autouse=True)
def _isolated_state():
    """每个用例前：清表 + 清 agent 内存历史/定位缓存。"""
    with _db.get_db() as conn:
        for tbl in _TABLES_TO_CLEAN:
            conn.execute(f"DELETE FROM {tbl}")
    # 清 agent 内存缓存，避免跨用例串历史
    try:
        from agent import agent as _agent_mod
        _agent_mod._SESSIONS.clear()
    except Exception:
        pass
    try:
        from agent import session_store
        session_store._LOCATIONS.clear()
        session_store._PINNED.clear()
    except Exception:
        pass
    yield


@pytest.fixture
def app():
    """只挂载 agent router 的最小 app（绕过 main.lifespan 重服务）。"""
    from routes.agent import router as agent_router
    a = FastAPI()
    a.include_router(agent_router)
    return a


@pytest.fixture
def client(app):
    return TestClient(app)

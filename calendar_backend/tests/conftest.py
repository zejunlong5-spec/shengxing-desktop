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
# 必须强制覆盖：若从已设置生产 DB_PATH 的终端/应用环境运行 pytest，
# setdefault 会保留该路径，下面的清表夹具可能误删生产数据。
# Each pytest process gets its own database. Parallel acceptance runs must not
# delete one another's fixed session ids (for example "sc1") between requests.
os.environ["DB_PATH"] = os.path.join(
    tempfile.gettempdir(), f"shengxing_test_{os.getpid()}.db"
)

# 单元/路由测试绝不依赖真实的本地学生服务（8001）：.env 可能开启了
# SHENGXING_LOCAL_ROUTER_ENABLED，若不强制关闭，首轮请求会真实访问模型，
# 既拖慢测试，也会改变工具调用与回复（如 search_poi 追加地图链接），
# 还会干扰并发时序断言。需要测试本地路由的用例自行 monkeypatch 为 1。
# 用 "0" 而不是 setdefault：必须压过 shell 与 .env 的开启值；
# 后续 load_dotenv() 默认 override=False，不会覆盖这里已存在的 0。
os.environ["SHENGXING_LOCAL_ROUTER_ENABLED"] = "0"

# 测试环境禁用在线 ASR 优先通道：否则开发机 .env / 系统环境里配了 ASR_CLOUD=qwen
# 会让 asr_service 单测真实请求云端（慢且可能因网络失败）。需要云通道路由的用例
# 自行 monkeypatch asr_service._CLOUD / _CLOUD_NAME。
os.environ["ASR_CLOUD"] = ""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import db as _db

# 测试涉及的表（每个用例前清空，保证隔离）
_TABLES_TO_CLEAN = (
    "chat_messages", "chat_sessions", "user_memory",
    "chat_message_vec_local",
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
        _agent_mod._offline_pending.clear()
        _agent_mod._event_confirm_pending.clear()
        _agent_mod._event_confirm_epoch.clear()
    except Exception:
        pass
    try:
        from agent import session_store
        session_store._LOCATIONS.clear()
        session_store._PINNED.clear()
    except Exception:
        pass
    try:
        import intent
        intent._KNOWN_PLACES_CACHE = None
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

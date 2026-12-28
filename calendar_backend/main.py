import faulthandler, os
try:
    _fh_path = os.path.join(os.environ.get('APPDATA', ''), '声行', 'backend_crash.log')
    _fh = open(_fh_path, 'a', encoding='utf-8')
    faulthandler.enable(file=_fh, all_threads=True)
except Exception:
    pass

# ── 关键修复：Windows TIME_WAIT 陷阱 ────────────────────────────────
# 杀残留后端后端口会进入 TIME_WAIT 状态（Windows 默认 120s），
# asyncio 默认的 SO_REUSEADDR 在 Windows 上行为不一致，显式设置。
import socket
_original_socket_init = socket.socket.__init__
def _socket_init_with_reuse(self, family=-1, type=-1, proto=-1, fileno=None):
    _original_socket_init(self, family, type, proto, fileno)
    try:
        self.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except Exception:
        pass
socket.socket.__init__ = _socket_init_with_reuse

from dotenv import load_dotenv
# 显式指定 .env 路径（Electron spawn pythonw 时 cwd 可能不是 calendar_backend）
import os as _os
_env_path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".env")
load_dotenv(_env_path)

import os
import asyncio
import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from loguru import logger

from db import init_db
from crud import seed_stations, purge_expired
from reminder import start_reminder_loop, set_broadcast, stop_reminder_loop
from routes.events   import router as events_router
from routes.voice    import router as voice_router
from routes.sse      import router as sse_router
from routes.agenda   import router as agenda_router     # Day4 新增
from routes.stations import router as stations_router   # Day4 车站数据
from routes.flights  import router as flights_router    # 机票查询
from routes.stats    import router as stats_router      # 参赛成果统计
from routes.agent    import router as agent_router      # 智能助手（LLM agent）
from routes.llm      import router as llm_router        # LLM 供应商状态/切换
from routes.vision   import router as vision_router     # 屏幕读取（截图→视觉模型→朗读文本）
from routes.news     import router as news_router       # 每日时事热点（联网搜索+摘要）
from routes.workflow import router as workflow_router   # Phase 4: 工作流录制/回放
from routes.sign    import router as sign_router       # Phase 6: 手语识别 (MediaPipe Hands)
from routes.face    import router as face_router       # Phase 7: 表情/人脸识别 (MediaPipe Face Landmarker)
from routes.tts      import router as tts_router       # Phase 7: 本地 TTS
from routes.memory  import router as memory_router  # Phase 7: 记忆向量搜索 (n-gram 零依赖嵌入)
from routes.sse      import broadcast, bind_loop
from config import CORS_ORIGINS, REMINDER_SCAN_INTERVAL


def _refresh_stations_safe():
    """后台循环刷新车站/机场数据：启动时一次，之后每 24 小时一次。"""
    import time
    from crud import _REFRESH_INTERVAL_HOURS
    while True:
        try:
            n = seed_stations()
            if n:
                logger.info(f"车站/机场数据刷新完成：{n} 条")
        except Exception as e:
            logger.warning(f"车站/机场数据刷新失败：{e}")
        time.sleep(_REFRESH_INTERVAL_HOURS * 3600)


def _warmup_news_safe():
    """后台预取今日新闻热点，避免用户第一次说「念新闻」时等 10 秒以上的联网 + 摘要。"""
    try:
        from agent.tools import _query_news
        _query_news({})
        logger.info("新闻热点预热完成")
    except Exception as e:
        logger.debug(f"新闻预热未成功（不影响使用）: {e}")


def _warmup_asr_safe():
    """后台预加载 ASR 模型，避免用户第一句话承担冷启动。"""
    from config import ASR_BACKEND
    try:
        if ASR_BACKEND == "funasr":
            from funasr_asr import _check_available
            if _check_available():
                logger.info("ASR FunASR 预热完成（exe + 模型就绪）")
            else:
                logger.warning("ASR FunASR 预热：exe/模型缺失，将在首次识别时报错")
        elif ASR_BACKEND == "whisper":
            from whisper_asr import _get_model
            _get_model()
            logger.info("ASR Whisper 预热完成")
        else:
            logger.info(f"ASR {ASR_BACKEND} 无需预热（云端/轻量后端）")
    except Exception as e:
        logger.warning(f"ASR {ASR_BACKEND} 预热失败（不影响服务启动）: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ────────────────────────────────────────────────────
    init_db()
    purge_expired()                         # 清理过期事件，避免死行累积
    # Day4：初始化车站表（幂等）—— 放后台线程，避免阻塞窗口启动
    threading.Thread(target=_refresh_stations_safe, name="stations-refresh", daemon=True).start()
    threading.Thread(target=_warmup_asr_safe, name="asr-warmup", daemon=True).start()
    bind_loop(asyncio.get_running_loop())   # Day3：让后台线程能跨线程推 SSE
    set_broadcast(broadcast)                # Day1：注入广播，解除循环依赖
    start_reminder_loop(interval=REMINDER_SCAN_INTERVAL)   # Day3：select_due 版提醒轮询
    from agenda.train_query import warmup_rail_cookie
    warmup_rail_cookie()                        # 预热 12306 Cookie，避免首次查询降级
    # 新闻预热放最后且延迟 8 秒：不跟 ASR/车站抢启动带宽
    threading.Timer(8.0, _warmup_news_safe).start()
    logger.info("声行服务启动")
    yield
    # ── 关闭 ────────────────────────────────────────────────────
    stop_reminder_loop()                    # Day3：优雅停止后台线程
    logger.info("服务关闭")


app = FastAPI(title="声行 API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    # Electron 以 file:// 加载时 Origin 为 null；本地直连 127.0.0.1 也放行
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?|file://.*|null)$",
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(events_router)
app.include_router(voice_router)
app.include_router(sse_router)
app.include_router(agenda_router)                     # Day4 新增
app.include_router(stations_router)                   # Day4 车站数据
app.include_router(flights_router)                    # 机票查询
app.include_router(stats_router)                      # 参赛成果统计
app.include_router(agent_router)                      # 智能助手（LLM agent）
app.include_router(llm_router)                        # LLM 供应商状态/切换
app.include_router(vision_router)                     # 屏幕读取（截图→视觉模型→朗读文本）
app.include_router(news_router)                       # 每日时事热点
app.include_router(workflow_router)                   # Phase 4: 工作流录制/回放
app.include_router(sign_router)                        # Phase 6: 手语识别
app.include_router(face_router)                       # Phase 7: 表情/人脸识别
app.include_router(tts_router)
app.include_router(memory_router)                       # Phase 7: 记忆向量搜索


@app.get("/api/health")
def health():
    """轻量健康检查：供 Electron 判断 8000 上的实例是否连的是当前用户库。

    背景：后端异常退出后可能残留孤儿进程仍占着 8000；旧逻辑只探测端口能连就
    盲目复用，若孤儿启动时未带 DB_PATH（或指向别的库），会读到空库，表现为
    日程/统计全部归零。返回 db_path 让主进程在复用前校验。
    """
    from db import DB_PATH
    return {
        "status": "ok",
        "db_path": str(DB_PATH),
        "pid": os.getpid(),
    }

# 部署模式：提供前端静态文件（API 路由未命中时回退到 SPA）
_FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "frontend_dist")
if os.path.isdir(_FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=_FRONTEND_DIR, html=True), name="frontend")

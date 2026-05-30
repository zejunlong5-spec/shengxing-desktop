from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from db import init_db
from reminder import start_reminder_loop, set_broadcast
from routes.events import router as events_router
from routes.voice  import router as voice_router
from routes.sse    import router as sse_router
from routes.sse    import broadcast
from config import CORS_ORIGINS, REMINDER_SCAN_INTERVAL


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ────────────────────────────────────────────────────
    init_db()
    set_broadcast(broadcast)       # 注入 broadcast，解除循环依赖
    start_reminder_loop(interval=REMINDER_SCAN_INTERVAL)
    logger.info("语音日历服务启动")
    yield
    # ── 关闭 ────────────────────────────────────────────────────
    logger.info("服务关闭")


app = FastAPI(title="语音日历 API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(events_router)
app.include_router(voice_router)
app.include_router(sse_router)

from dotenv import load_dotenv
load_dotenv()

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from db import init_db
from reminder import start_reminder_loop, set_broadcast, stop_reminder_loop
from routes.events import router as events_router
from routes.voice  import router as voice_router
from routes.sse    import router as sse_router
from routes.sse    import broadcast, bind_loop
from config import CORS_ORIGINS, REMINDER_SCAN_INTERVAL


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ────────────────────────────────────────────────────
    init_db()
    bind_loop(asyncio.get_running_loop())   # Day3：让后台线程能跨线程推 SSE
    set_broadcast(broadcast)                # Day1：注入广播，解除循环依赖
    start_reminder_loop(interval=REMINDER_SCAN_INTERVAL)   # Day3：select_due 版提醒轮询
    from agenda.train_query import warmup_rail_cookie
    warmup_rail_cookie()                        # 预热 12306 Cookie，避免首次查询降级
    logger.info("语音日历服务启动")
    yield
    # ── 关闭 ────────────────────────────────────────────────────
    stop_reminder_loop()                    # Day3：优雅停止后台线程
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

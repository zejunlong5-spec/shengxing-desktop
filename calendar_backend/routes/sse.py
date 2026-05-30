"""
SSE 推送（Day3 升级，drop-in 替换 Day1 的 routes/sse.py）。

关键难点：提醒检查跑在后台【线程】里（reminder.py），而 SSE 订阅者是
asyncio【协程】。线程不能直接往协程的 asyncio.Queue 塞数据，必须通过
事件循环的 call_soon_threadsafe 转交——这正是 Day1 broadcast 直接
put_nowait 的隐患所在。

保留接口：
  broadcast(data)   ← reminder 线程调用（名字不变，main.py 注入处零改动）
新增：
  bind_loop(loop)   ← main.py 启动时记录主事件循环，供跨线程投递
"""

import asyncio
import json
from typing import Set, Optional, AsyncGenerator, Dict
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse
from loguru import logger

router = APIRouter(tags=["推送"])

# 空闲时每隔这么多秒发一次心跳，防止反向代理/浏览器掐断空闲连接
HEARTBEAT_SECONDS = 15

_subscribers: Set[asyncio.Queue] = set()
_loop: Optional[asyncio.AbstractEventLoop] = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    """在 FastAPI lifespan 里调用，记录主事件循环供跨线程投递。"""
    global _loop
    _loop = loop
    logger.info("SSE 已绑定事件循环")


async def _event_generator() -> AsyncGenerator[Dict[str, str], None]:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.add(queue)
    logger.info(f"SSE 新连接，当前 {len(_subscribers)} 个")
    # 立即回一帧，让前端 EventSource 立刻进入 open 状态
    yield {"event": "open", "data": "connected"}
    try:
        while True:
            try:
                data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                yield {"event": "reminder", "data": json.dumps(data, ensure_ascii=False)}
            except asyncio.TimeoutError:
                yield {"event": "ping", "data": "keepalive"}   # 空闲心跳
    finally:
        _subscribers.discard(queue)
        logger.info(f"SSE 断开，剩余 {len(_subscribers)} 个")


def broadcast(data: dict) -> None:
    """
    由后台 reminder 线程调用：跨线程安全地投递给所有订阅者。
    通过 call_soon_threadsafe 把数据交给事件循环，再由生成器分发。
    """
    if not _subscribers:
        return
    if _loop is None:
        logger.warning("SSE 事件循环未绑定，消息被丢弃")
        return
    for q in list(_subscribers):
        try:
            _loop.call_soon_threadsafe(q.put_nowait, data)
        except RuntimeError:
            pass   # 循环已关闭（进程退出阶段），忽略


@router.get("/sse/reminders")
async def sse_reminders():
    """
    前端建立长连接后持续接收提醒推送。
    帧类型：open（首帧）/ reminder（提醒）/ ping（心跳）。
    EventSource 内置断线重连。
    """
    return EventSourceResponse(_event_generator())

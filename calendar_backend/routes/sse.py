import asyncio
import json
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

router = APIRouter(prefix="/sse", tags=["推送"])

_subscribers: list = []


async def _event_generator():
    queue = asyncio.Queue()
    _subscribers.append(queue)
    try:
        while True:
            data = await queue.get()
            yield {"event": "reminder", "data": json.dumps(data, ensure_ascii=False)}
    finally:
        _subscribers.remove(queue)


def broadcast(data: dict):
    """由 reminder 线程调用，向所有连接的前端推送"""
    for q in _subscribers:
        q.put_nowait(data)


@router.get("/reminders")
async def sse_reminders():
    """
    前端建立长连接后持续接收提醒推送。
    EventSource 内置断线重连，无需额外处理。
    """
    return EventSourceResponse(_event_generator())

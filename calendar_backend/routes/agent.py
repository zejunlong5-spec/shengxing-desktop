"""routes/agent.py —— 智能助手对话接口。"""
import asyncio
import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional
from loguru import logger

from response import ok, fail
from agent.agent import run_agent, reset_session, clear_task_context, summarize_for_speech
from agent.tools import get_tools
from agent import chat_store

router = APIRouter(prefix="/api/agent", tags=["智能助手"])

# ── #7 会话并发串行化 ──────────────────────────────────────────────
# 同一会话的并发请求会交错读写 agent._SESSIONS 内存历史，导致上下文错乱
# （A 请求的 append 被 B 请求覆盖、_get_history 懒加载重复触发等）。
# 在入口按 session_id 加锁串行化；asyncio.Lock 懒加载并绑定到运行中的事件循环。
_session_locks: dict[str, asyncio.Lock] = {}
_locks_guard = asyncio.Lock()   # 保护 _session_locks 的创建，避免并发重复建锁


async def _get_session_lock(session_id: str) -> asyncio.Lock:
    async with _locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            _session_locks[session_id] = lock
        return lock


class ChatReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    session_id: Optional[str] = Field("default", max_length=64)
    lat: Optional[float] = Field(None, description="用户当前纬度（前端定位）")
    lon: Optional[float] = Field(None, description="用户当前经度（前端定位）")
    # 已废弃：写操作确认是硬安全边界，HTTP 调用方不能关闭。
    # 字段暂时保留以兼容旧前端/旧测试，路由不会把它传给 run_agent。
    confirm_gate: Optional[bool] = Field(True, description="已废弃，服务端始终启用确认闸门")


class ResetReq(BaseModel):
    session_id: str = Field("default", max_length=64)


@router.post("/chat")
async def agent_chat(body: ChatReq):
    """跟智能助手说一句话，返回回复 + 中间工具调用步骤。"""
    location = None
    if body.lat is not None and body.lon is not None:
        location = {"lat": body.lat, "lon": body.lon}
    sid = body.session_id or "default"
    # 同会话串行：避免并发请求交错读写 _SESSIONS 导致历史错乱
    async with await _get_session_lock(sid):
        result = await run_agent(
            body.message, sid, location=location,
            confirm_gate=True,
        )
    return ok(result)


@router.post("/chat/stream")
async def agent_chat_stream(body: ChatReq):
    """SSE 流式对话：逐字推送回复，最后一帧 done 携带完整 result。

    帧格式（text/event-stream）：
      event: delta  data: "文本增量"
      event: done   data: {完整 result，含 reply/steps/usage/...}
      event: error  data: {"message": "..."}
    客户端应在 done 时用其 reply 回填（后处理后的最终文本），避免流式原文与
    最终 sanitize 结果不一致；失败时回落到非流式 /chat。
    """
    location = None
    if body.lat is not None and body.lon is not None:
        location = {"lat": body.lat, "lon": body.lon}
    sid = body.session_id or "default"

    async def _event_gen():
        q: "asyncio.Queue[tuple]" = asyncio.Queue()

        def _push_delta(piece: str) -> None:
            # run_agent 在主事件循环协程里回调，put_nowait 同线程安全。
            # done.reply 是清洗后的权威文本，到达后替换流式累积内容。
            try:
                q.put_nowait(("delta", piece))
            except RuntimeError:
                pass

        async def _runner():
            try:
                async with await _get_session_lock(sid):
                    result = await run_agent(
                        body.message, sid, location=location,
                        confirm_gate=True, on_delta=_push_delta,
                    )
                q.put_nowait(("done", result))
            except Exception as e:   # noqa: BLE001 — 透传给前端 error 帧
                logger.exception("agent chat_stream 执行失败")
                q.put_nowait(("error", str(e)))

        task = asyncio.create_task(_runner())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=30)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"   # 心跳注释行，防代理/浏览器掐断空闲连接
                    continue
                kind, payload = item
                if kind == "delta":
                    yield f"event: delta\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                elif kind == "done":
                    yield f"event: done\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    break
                else:  # error
                    yield (f"event: error\ndata: "
                           f"{json.dumps({'message': payload}, ensure_ascii=False)}\n\n")
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(_event_gen(), media_type="text/event-stream")


@router.post("/reset")
def agent_reset(body: ResetReq):
    """清空某个会话的对话历史（「新对话」按钮用）。"""
    reset_session(body.session_id)
    return ok(msg=f"会话 {body.session_id} 已重置")


@router.post("/clear-task")
def agent_clear_task(body: ResetReq):
    """只清除任务槽位/查询结果/待确认操作，保留对话历史。"""
    clear_task_context(body.session_id)
    return ok(msg="当前任务上下文已清除")


@router.get("/tools")
def agent_tools():
    """返回当前 agent 可用的工具名列表（前端展示能力用）。"""
    return ok([t["function"]["name"] for t in get_tools()])


# ── 会话历史管理（持久化在 SQLite，桌宠/助手共用同一 session_id）──────────

class NewSessionReq(BaseModel):
    title: Optional[str] = Field("新对话", max_length=50)
    session_id: Optional[str] = Field(None, max_length=64)


class RenameSessionReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=50)


@router.get("/sessions")
def list_sessions():
    """历史会话列表（按最近消息倒序）。存储失败不能伪装成“没有会话”。"""
    try:
        return ok(chat_store.list_sessions())
    except Exception:
        fail("会话列表暂时无法读取，请稍后重试", 503)


@router.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str):
    """取某个会话的全部消息（按时间正序）。读取失败不返回空历史。"""
    try:
        return ok(chat_store.get_messages(session_id))
    except Exception:
        fail("聊天记录暂时无法读取，请稍后重试", 503)


@router.post("/sessions")
def create_session(body: NewSessionReq):
    """新建一个空会话，返回会话元信息。"""
    try:
        sid = chat_store.create_session(body.session_id, body.title)
        session = chat_store.get_session(sid)
    except Exception:
        fail("会话暂时无法创建，请稍后重试", 503)
    if not session:
        fail("会话创建后未能确认，请刷新列表后重试", 503)
    return ok(session)


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    """删除会话及其全部消息，同时清后端内存上下文与定位锚定。"""
    reset_session(session_id)          # 清内存 _SESSIONS + session_store 定位
    try:
        # False 仅表示会话本来不存在；重复删除可幂等成功。异常则不能报成功。
        chat_store.delete_session(session_id)
    except Exception:
        fail("会话暂时无法删除，请稍后重试", 503)
    return ok(msg=f"会话 {session_id} 已删除")


@router.patch("/sessions/{session_id}")
def rename_session(session_id: str, body: RenameSessionReq):
    """重命名会话。"""
    chat_store.rename_session(session_id, body.title)
    return ok(chat_store.get_session(session_id))


class SummarizePageReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    exclude: Optional[str] = Field("", max_length=4000, description="已说过的内容，补充时避开")


@router.post("/summarize-page")
async def summarize_page(body: SummarizePageReq):
    """把网页正文整合成一段口语化关键解读（关键数据用【】标注）供朗读；exclude 非空时只做补充。"""
    result = await summarize_for_speech(body.text, exclude=body.exclude or "")
    return ok(result)


# ── Phase 1：UIAutomation 控件树（电脑控制精准增强）─────────────────────

class ControlsReq(BaseModel):
    max_depth: Optional[int] = Field(8, ge=1, le=15)
    max_controls: Optional[int] = Field(80, ge=5, le=300)


@router.get("/controls")
async def list_controls(max_depth: int = 8, max_controls: int = 80):
    """读取当前前台窗口的 UIAutomation 控件树，返回带编号的扁平列表。"""
    from agent.control_tree import list_active_window_controls
    result = list_active_window_controls(
        max_depth=max_depth, max_controls=max_controls
    )
    if result["ok"]:
        return ok(result)
    # 失败也返回，让前端知道 fallback 了什么
    return ok(result, code=40000 if result.get("fallback") else 50000)


class ClickControlReq(BaseModel):
    control_id: Optional[int] = Field(None, ge=1, description="list_controls 返回的编号")
    automation_id: Optional[str] = Field(None, max_length=200)
    control_type: Optional[str] = Field(None, max_length=50)
    name_contains: Optional[str] = Field(None, max_length=100)


@router.post("/controls/click")
async def click_control(body: ClickControlReq):
    """精准点击活动窗口中的一个控件。任一定位方式命中即可。"""
    from agent.control_tree import click_control
    result = click_control(
        control_id=body.control_id,
        automation_id=body.automation_id,
        control_type=body.control_type,
        name_contains=body.name_contains,
    )
    if result["ok"]:
        return ok(result)
    return ok(result, code=40000 if result.get("fallback") else 50000)

"""routes/agent.py —— 智能助手对话接口。"""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Optional

from response import ok
from agent.agent import run_agent, reset_session, summarize_for_speech
from agent.tools import get_tools
from agent import chat_store

router = APIRouter(prefix="/api/agent", tags=["智能助手"])


class ChatReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    session_id: Optional[str] = Field("default", max_length=64)
    lat: Optional[float] = Field(None, description="用户当前纬度（前端定位）")
    lon: Optional[float] = Field(None, description="用户当前经度（前端定位）")


class ResetReq(BaseModel):
    session_id: str = Field("default", max_length=64)


@router.post("/chat")
async def agent_chat(body: ChatReq):
    """跟智能助手说一句话，返回回复 + 中间工具调用步骤。"""
    location = None
    if body.lat is not None and body.lon is not None:
        location = {"lat": body.lat, "lon": body.lon}
    result = await run_agent(body.message, body.session_id or "default",
                             location=location)
    return ok(result)


@router.post("/reset")
def agent_reset(body: ResetReq):
    """清空某个会话的对话历史（「新对话」按钮用）。"""
    reset_session(body.session_id)
    return ok(msg=f"会话 {body.session_id} 已重置")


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
    """历史会话列表（按最近消息倒序）。"""
    return ok(chat_store.list_sessions())


@router.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str):
    """取某个会话的全部消息（按时间正序）。"""
    return ok(chat_store.get_messages(session_id))


@router.post("/sessions")
def create_session(body: NewSessionReq):
    """新建一个空会话，返回会话元信息。"""
    sid = chat_store.create_session(body.session_id, body.title)
    return ok(chat_store.get_session(sid))


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    """删除会话及其全部消息，同时清后端内存上下文与定位锚定。"""
    reset_session(session_id)          # 清内存 _SESSIONS + session_store 定位
    chat_store.delete_session(session_id)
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

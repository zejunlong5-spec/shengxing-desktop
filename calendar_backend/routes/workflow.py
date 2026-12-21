"""Phase 4: 工作流管理 HTTP 路由"""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.control_tree import list_active_window_controls
from workflow import storage, recorder, replayer

router = APIRouter(prefix="/api/workflow", tags=["workflow"])


def _wrap(data: dict) -> dict:
    """统一返回包装：{status, message, data} — 和其他所有路由保持一致。
    之前只 return {"ok": ...} 导致前端 r.data?.ok 取不到。
    """
    ok = data.get("ok", True)
    msg = "" if ok else data.get("error", "操作失败")
    return {"status": "ok" if ok else "error", "message": msg, "data": data}


# ── 录制 ──────────────────────────────────────────

class StartReq(BaseModel):
    name: str = Field(..., max_length=80)
    description: str = Field("", max_length=200)
    capture_tool_calls: bool = True  # Phase 4c: 自动捕获 agent LLM 工具调用


@router.post("/start")
def start_recording(req: StartReq):
    result = recorder.start_recording(req.name, req.description, req.capture_tool_calls)
    return _wrap({"ok": True, **result} if result.get("ok") else {"ok": False, **result})


@router.post("/stop")
def stop_recording():
    result = recorder.stop_recording()
    return _wrap({"ok": True, **result} if result.get("ok") else {"ok": False, **result})


@router.get("/status")
def recording_status():
    return _wrap(recorder.recording_status())


# ── 管理 ──────────────────────────────────────────

@router.get("/list")
def list_workflows(limit: int = 50):
    return _wrap({"ok": True, "workflows": storage.list_workflows(limit=limit)})


@router.get("/{workflow_id}")
def get_workflow(workflow_id: int):
    wf = storage.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return _wrap({"ok": True, "workflow": wf})


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: int):
    ok = storage.delete_workflow(workflow_id)
    return _wrap({"ok": ok, "workflow_id": workflow_id})


# ── 导出/导入 ──────────────────────────────────────────

@router.get("/{workflow_id}/export")
def export_workflow(workflow_id: int):
    text = storage.export_json(workflow_id)
    if not text:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return _wrap({"ok": True, "json": text})


class ImportReq(BaseModel):
    data_json: str = Field(..., alias="json")
    name: Optional[str] = None


@router.post("/import")
def import_workflow(req: ImportReq):
    wid = storage.import_json(req.data_json, name=req.name)
    if not wid:
        return _wrap({"ok": False, "error": "JSON 解析失败或无步骤"})
    return _wrap({"ok": True, "workflow_id": wid})


# ── 回放 ──────────────────────────────────────────

class PlayReq(BaseModel):
    speed: float = Field(1.0, ge=0.1, le=10.0)
    stop_on_error: bool = False


@router.post("/{workflow_id}/play")
async def play_workflow(workflow_id: int, req: PlayReq):
    """回放工作流。同步阻塞（可能几秒到几分钟），前端应考虑超时。"""
    result = await asyncio.to_thread(
        replayer.play_workflow, workflow_id, req.speed, req.stop_on_error
    )
    return _wrap(result)


# ── 录制辅助：带 record 标记的控件操作 ────────────────────

class RecordClickReq(BaseModel):
    control_id: Optional[int] = Field(None, ge=1)
    automation_id: Optional[str] = Field(None, max_length=200)
    control_type: Optional[str] = Field(None, max_length=50)
    name_contains: Optional[str] = Field(None, max_length=100)


@router.post("/record-click")
def record_and_click(req: RecordClickReq):
    """录制 + 执行一步点击（仅在录制中有效）。"""
    params = req.model_dump(exclude_none=True)

    window_title = ""
    scan = list_active_window_controls(max_controls=1)
    if scan.get("ok"):
        window_title = scan.get("window_title", "")
    rec_result = recorder.record_step("click_control", params, window_title=window_title)

    from agent.control_tree import click_control
    exec_result = click_control(
        control_id=req.control_id,
        automation_id=req.automation_id,
        control_type=req.control_type,
        name_contains=req.name_contains,
    )
    return _wrap({
        "ok": exec_result.get("ok", False),
        "recording": rec_result.get("ok", False),
        "step_index": rec_result.get("step_index"),
        "execution": exec_result,
    })

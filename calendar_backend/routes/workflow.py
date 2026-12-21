"""Phase 4: 工作流管理 HTTP 路由"""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.control_tree import list_active_window_controls
from workflow import storage, recorder, replayer

router = APIRouter(prefix="/api/workflow", tags=["workflow"])


# ── 录制 ──────────────────────────────────────────

class StartReq(BaseModel):
    name: str = Field(..., max_length=80)
    description: str = Field("", max_length=200)
    capture_tool_calls: bool = True  # Phase 4c: 自动捕获 agent LLM 工具调用


@router.post("/start")
def start_recording(req: StartReq):
    result = recorder.start_recording(req.name, req.description, req.capture_tool_calls)
    if not result.get("ok"):
        return {"ok": False, **result}
    return {"ok": True, **result}


@router.post("/stop")
def stop_recording():
    result = recorder.stop_recording()
    if not result.get("ok"):
        return {"ok": False, **result}
    return {"ok": True, **result}


@router.get("/status")
def recording_status():
    return recorder.recording_status()


# ── 管理 ──────────────────────────────────────────

@router.get("/list")
def list_workflows(limit: int = 50):
    return {"ok": True, "workflows": storage.list_workflows(limit=limit)}


@router.get("/{workflow_id}")
def get_workflow(workflow_id: int):
    wf = storage.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return {"ok": True, "workflow": wf}


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: int):
    ok = storage.delete_workflow(workflow_id)
    return {"ok": ok, "workflow_id": workflow_id}


# ── 导出/导入 ──────────────────────────────────────────

@router.get("/{workflow_id}/export")
def export_workflow(workflow_id: int):
    text = storage.export_json(workflow_id)
    if not text:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return {"ok": True, "json": text}


class ImportReq(BaseModel):
    data_json: str = Field(..., alias="json")
    name: Optional[str] = None


@router.post("/import")
def import_workflow(req: ImportReq):
    wid = storage.import_json(req.data_json, name=req.name)
    if not wid:
        return {"ok": False, "error": "JSON 解析失败或无步骤"}
    return {"ok": True, "workflow_id": wid}


# ── 回放 ──────────────────────────────────────────

class PlayReq(BaseModel):
    speed: float = Field(1.0, ge=0.1, le=10.0)
    stop_on_error: bool = False


@router.post("/{workflow_id}/play")
async def play_workflow(workflow_id: int, req: PlayReq):
    """回放工作流。同步阻塞（可能几秒到几分钟），前端应考虑超时。"""
    # 线程池里跑，不阻塞事件循环
    result = await asyncio.to_thread(
        replayer.play_workflow, workflow_id, req.speed, req.stop_on_error
    )
    if not result.get("ok"):
        # 工作流不存在等
        return result
    return result


# ── 录制辅助：带 record 标记的控件操作 ────────────────────
#
# 前端可以在正常调 /api/agent/controls/click 时加 record=true 标记
# （已在 agent.py 的 controls/click 路由里拦截处理）。
# 这里提供一个"录制专用"入口，方便独立测试。
#

class RecordClickReq(BaseModel):
    control_id: Optional[int] = Field(None, ge=1)
    automation_id: Optional[str] = Field(None, max_length=200)
    control_type: Optional[str] = Field(None, max_length=50)
    name_contains: Optional[str] = Field(None, max_length=100)


@router.post("/record-click")
def record_and_click(req: RecordClickReq):
    """录制 + 执行一步点击（仅在录制中有效）。"""
    params = req.model_dump(exclude_none=True)

    # 先记录
    window_title = ""
    scan = list_active_window_controls(max_controls=1)
    if scan.get("ok"):
        window_title = scan.get("window_title", "")
    rec_result = recorder.record_step("click_control", params, window_title=window_title)

    # 再执行（和正常 controls/click 一样）
    from agent.control_tree import click_control
    exec_result = click_control(
        control_id=req.control_id,
        automation_id=req.automation_id,
        control_type=req.control_type,
        name_contains=req.name_contains,
    )
    return {
        "ok": exec_result.get("ok", False),
        "recording": rec_result.get("ok", False),
        "step_index": rec_result.get("step_index"),
        "execution": exec_result,
    }

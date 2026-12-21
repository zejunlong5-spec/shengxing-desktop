"""Phase 4: 工作流录制器 — 内存缓冲 + 手动 stop 时写库。

设计选择：不 hook control_tree.py 的 click_control（会污染生产代码），
而是独立的"手动录制模式"：用户调 /api/workflow/start → 手动调若干
/api/agent/controls/click（带 record=true）→ /api/workflow/stop。

录制状态是进程内单例（最多一个同时录制）。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

from loguru import logger

from . import storage

# ── 全局录制状态 ──────────────────────────────────
_recording: Optional[Dict[str, Any]] = None
_recording_lock = threading.Lock()
MAX_RECORD_SECONDS = 300    # 5 分钟上限，防止误录大段
MAX_RECORD_STEPS = 100      # 步骤上限


def is_recording() -> bool:
    with _recording_lock:
        return _recording is not None


def start_recording(name: str, description: str = "",
                    capture_tool_calls: bool = True) -> Dict[str, Any]:
    """开始录制。

    capture_tool_calls=True 时 agent 轮 LLM 工具调用会被自动捕获成
    tool_call action；前端 WorkflowPanel 默认开启。
    """
    global _recording
    with _recording_lock:
        if _recording is not None:
            return {"ok": False, "error": "已有录制进行中", "workflow_id": _recording["workflow_id"]}
        wid = storage.create_workflow(name, description)
        _recording = {
            "workflow_id": wid,
            "name": name,
            "capture_tool_calls": bool(capture_tool_calls),
            "started_at": time.time(),
            "last_step_at": time.time(),
            "step_index": 0,
            "steps": [],
        }
        logger.info(f"workflow 录制开始: id={wid} name='{name}' capture_tool_calls={capture_tool_calls}")
        return {"ok": True, "workflow_id": wid}


def record_step(action: str, params: Dict[str, Any],
                window_title: str = "") -> Dict[str, Any]:
    """录制一个步骤。被 /api/agent/controls/click 的 record=true 分支调用。"""
    with _recording_lock:
        if _recording is None:
            return {"ok": False, "error": "未在录制"}
        elapsed = time.time() - _recording["started_at"]
        if elapsed > MAX_RECORD_SECONDS:
            _auto_stop("超过 5 分钟上限")
            return {"ok": False, "error": "录制超时，已自动停止"}
        if _recording["step_index"] >= MAX_RECORD_STEPS:
            _auto_stop("达到 100 步上限")
            return {"ok": False, "error": "步数上限，已自动停止"}

        now = time.time()
        delay_ms = int((now - _recording["last_step_at"]) * 1000)
        _recording["last_step_at"] = now

        step = {
            "action": action,
            "params": params,
            "delay_ms": delay_ms,
            "window_title": window_title,
            "step_index": _recording["step_index"],
        }
        _recording["steps"].append(step)
        _recording["step_index"] += 1
        return {"ok": True, "step_index": step["step_index"]}


# ── Phase 4c: 从 agent tool_calls 自动捕获 ─────────────────────

def record_tool_call(tool_name: str, tool_args: Dict[str, Any],
                     tool_ok: bool = True) -> Optional[int]:
    """由 agent.py 工具执行后调用——把 LLM 调的业务工具录成 tool_call action。

    Returns: step_index（None 表示没在录制或已关自动捕获）
    """
    # 轻量：不用持锁判断，_is_recording 先做 fast-path
    if not _is_recording_fastpath():
        return None
    with _recording_lock:
        if _recording is None or not _recording.get("capture_tool_calls", True):
            return None
        # 同样应用上限
        elapsed = time.time() - _recording["started_at"]
        if elapsed > MAX_RECORD_SECONDS or _recording["step_index"] >= MAX_RECORD_STEPS:
            _auto_stop("tool_call 触发自动停止")
            return None

        now = time.time()
        delay_ms = int((now - _recording["last_step_at"]) * 1000)
        _recording["last_step_at"] = now

        step = {
            "action": "tool_call",
            "params": {
                "tool_name": tool_name,
                "tool_args": tool_args or {},
                "tool_ok": bool(tool_ok),
            },
            "delay_ms": delay_ms,
            "window_title": "",
            "step_index": _recording["step_index"],
        }
        _recording["steps"].append(step)
        idx = _recording["step_index"]
        _recording["step_index"] += 1
        return idx


def _is_recording_fastpath() -> bool:
    """不加锁的快速检查——失败就是没在录，省下 hot path 的锁开销。"""
    return _recording is not None


def stop_recording() -> Dict[str, Any]:
    """停止录制：把缓冲写入 DB，返回摘要。"""
    global _recording
    with _recording_lock:
        if _recording is None:
            return {"ok": False, "error": "未在录制"}
        rec = _recording
        _recording = None

    wid = rec["workflow_id"]
    # 写入 DB（在锁外，避免持锁时间太长）
    for step in rec["steps"]:
        storage.add_step(
            workflow_id=wid,
            step_index=step["step_index"],
            action=step["action"],
            params=step["params"],
            delay_ms=step["delay_ms"],
            window_title=step["window_title"],
        )
    duration_ms = int((time.time() - rec["started_at"]) * 1000)
    logger.info(f"workflow 录制结束: id={wid} steps={len(rec['steps'])} duration={duration_ms}ms")
    return {
        "ok": True,
        "workflow_id": wid,
        "steps": len(rec["steps"]),
        "duration_ms": duration_ms,
        "name": rec["name"],
    }


def _auto_stop(reason: str) -> None:
    rec = _recording
    _recording = None
    if rec:
        for step in rec["steps"]:
            storage.add_step(
                workflow_id=rec["workflow_id"],
                step_index=step["step_index"],
                action=step["action"],
                params=step["params"],
                delay_ms=step["delay_ms"],
                window_title=step["window_title"],
            )
        logger.warning(f"workflow 录制自动停止 ({reason}): id={rec['workflow_id']}")


def recording_status() -> Dict[str, Any]:
    with _recording_lock:
        if _recording is None:
            return {"recording": False}
        elapsed = int((time.time() - _recording["started_at"]) * 1000)
        return {
            "recording": True,
            "workflow_id": _recording["workflow_id"],
            "name": _recording["name"],
            "elapsed_ms": elapsed,
            "steps": _recording["step_index"],
            "remaining_ms": max(0, MAX_RECORD_SECONDS * 1000 - elapsed),
        }

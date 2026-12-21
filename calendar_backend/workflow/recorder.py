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


def start_recording(name: str, description: str = "") -> Dict[str, Any]:
    """开始录制：清空缓冲，记录起始时间。返回 {ok, workflow_id}。"""
    global _recording
    with _recording_lock:
        if _recording is not None:
            return {"ok": False, "error": "已有录制进行中", "workflow_id": _recording["workflow_id"]}
        wid = storage.create_workflow(name, description)
        _recording = {
            "workflow_id": wid,
            "name": name,
            "started_at": time.time(),
            "last_step_at": time.time(),
            "step_index": 0,
            "steps": [],  # [{action, params, delay_ms, window_title}]
        }
        logger.info(f"workflow 录制开始: id={wid} name='{name}'")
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

"""Phase 4: 工作流回放器 — 读 DB 步骤序列 → 按 delay_ms 重放。

回放机制：
- click_control → 直接调 agent.control_tree.click_control()
- 遇到控件找不到 → 标记 failed 继续（不中断整条工作流）
- parse_command 安全审计（回放也走黑名单）
- 支持 speed 倍率（0.5x ~ 5x）
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from loguru import logger

from . import storage
from agent.control_tree import click_control as _click_control


def play_workflow(workflow_id: int, speed: float = 1.0,
                  stop_on_error: bool = False) -> Dict[str, Any]:
    """回放一个工作流。同步阻塞调用，时间 = Σ(delay_ms) * speed + 执行时间。

    Returns:
      {ok, workflow_id, total, succeeded, failed, results:[...]}
    """
    wf = storage.get_workflow(workflow_id)
    if not wf or not wf.get("steps"):
        return {"ok": False, "error": "工作流不存在或无步骤", "workflow_id": workflow_id}

    steps = wf["steps"]
    speed = max(0.1, min(10.0, float(speed)))
    results: List[Dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for i, step in enumerate(steps):
        delay_ms = step.get("delay_ms", 0)
        # 跳过录制时的间隔（speed 倍率），但步骤间加一个最小 50ms 给窗口响应
        wait = max(50, int(delay_ms / speed)) / 1000.0
        if i > 0:
            time.sleep(wait)

        action = step.get("action", "")
        params = step.get("params", {})

        if action == "click_control":
            result = _safe_click(params)
        else:
            result = {"ok": False, "error": f"未知 action: {action}", "fallback": True}

        entry = {
            "step_index": step.get("step_index", i),
            "action": action,
            "ok": result.get("ok", False),
            "error": result.get("error"),
            "fallback": result.get("fallback", False),
            "elapsed_ms": result.get("elapsed_ms"),
        }
        results.append(entry)
        if result.get("ok"):
            succeeded += 1
        else:
            failed += 1
            if stop_on_error:
                logger.warning(f"workflow 播放中断 @ step {i}: {result.get('error')}")
                break

    total_ms = sum(r.get("elapsed_ms", 0) or 0 for r in results)
    logger.info(f"workflow 回放结束: id={workflow_id} ok={succeeded}/{len(results)} failed={failed}")
    return {
        "ok": True,
        "workflow_id": workflow_id,
        "name": wf.get("name"),
        "total": len(steps),
        "succeeded": succeeded,
        "failed": failed,
        "speed": speed,
        "elapsed_ms": total_ms,
        "results": results,
    }


def _safe_click(params: Dict[str, Any]) -> Dict[str, Any]:
    """包一层 click_control，捕获所有异常 + parse_command 审计。"""
    # parse_command 安全审计（和 computer_control.py 一致）
    dangerous = ("cmd", "powershell", "taskkill", "shutdown", "reg",
                 "net user", "del /s", "format ")
    param_str = json_safe(params)
    for kw in dangerous:
        if kw in param_str.lower():
            return {"ok": False, "error": f"安全审计拦截: 包含 '{kw}'", "fallback": True}

    try:
        return _click_control(
            control_id=params.get("control_id"),
            automation_id=params.get("automation_id"),
            control_type=params.get("control_type"),
            name_contains=params.get("name_contains"),
        )
    except Exception as e:
        logger.exception(f"workflow click_control 异常")
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "fallback": True}


def json_safe(obj: Any) -> str:
    """极简 JSON 序列化（不引入 json import）。"""
    import json as _json
    try:
        return _json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        return str(obj)

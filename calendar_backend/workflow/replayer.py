"""Phase 4: 工作流回放器 — 读 DB 步骤序列 → 按 delay_ms 重放。

回放机制（Phase 4c 扩展）：
- click_control → agent.control_tree.click_control()
- tool_call     → agent.execute_tool()（会话 session_id=__workflow_replay__，
                  跳过 confirm gate，因为回放是用户主动触发的）
- parse_command 安全审计（回放也走黑名单）
- 遇到控件找不到 / 工具不存在 → 标记 failed 继续（graceful fail）
- 支持 speed 倍率（0.1x ~ 10x）
"""
from __future__ import annotations

import json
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
        elif action == "tool_call":
            result = _safe_tool_call(params)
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

    t0 = time.time()
    try:
        r = _click_control(
            control_id=params.get("control_id"),
            automation_id=params.get("automation_id"),
            control_type=params.get("control_type"),
            name_contains=params.get("name_contains"),
        )
        r["elapsed_ms"] = int((time.time() - t0) * 1000)
        return r
    except Exception as e:
        logger.exception(f"workflow click_control 异常")
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "fallback": True,
                "elapsed_ms": int((time.time() - t0) * 1000)}


def _safe_tool_call(params: Dict[str, Any]) -> Dict[str, Any]:
    """回放一个业务工具调用。

    跳过 confirm gate（workflow replay 是用户主动触发的），但保留黑名单审计。
    用独立会话 __workflow_replay__，不影响真实用户会话。
    """
    tool_name = params.get("tool_name", "")
    tool_args = params.get("tool_args", {})

    # 黑名单审计：工具名 + 参数
    dangerous = ("cmd", "powershell", "taskkill", "shutdown", "reg",
                 "net user", "del /s", "format ")
    hay = f"{tool_name} {json_safe(tool_args)}".lower()
    for kw in dangerous:
        if kw in hay:
            return {"ok": False, "error": f"安全审计拦截: 包含 '{kw}'", "fallback": True}

    # 导入 execute_tool（懒加载，避免 agent 模块循环依赖）
    try:
        from agent.agent import execute_tool, get_tool_names
    except Exception as e:  # noqa: BLE001
        logger.exception("execute_tool 导入失败")
        return {"ok": False, "error": f"execute_tool 不可用: {e}", "fallback": True}

    if tool_name not in get_tool_names():
        return {"ok": False, "error": f"未知工具: {tool_name}", "fallback": True}

    t0 = time.time()
    try:
        # 用 replay 专属 session_id；confirm gate 在 agent._run_one 里，
        # 但回放不经过 _run_one → 这里直接调 execute_tool 即可绕过。
        raw = execute_tool(tool_name, tool_args, session_id="__workflow_replay__")
        try:
            envelope = json.loads(raw)
            ok = isinstance(envelope, dict) and envelope.get("ok") is True
        except (TypeError, ValueError):
            ok = False
            envelope = {"ok": False, "raw": raw[:200]}
        elapsed_ms = int((time.time() - t0) * 1000)
        return {
            "ok": ok,
            "tool_result": envelope.get("data") or envelope.get("msg") or envelope,
            "elapsed_ms": elapsed_ms,
        }
    except Exception as e:  # noqa: BLE001
        logger.exception(f"workflow tool_call 异常: {tool_name}")
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "fallback": True,
                "elapsed_ms": int((time.time() - t0) * 1000)}


def json_safe(obj: Any) -> str:
    """极简 JSON 序列化（不引入 json import）。"""
    import json as _json
    try:
        return _json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        return str(obj)

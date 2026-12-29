"""UIAutomation 控件树读取 + 精准点击（Phase 1 增强）

对标 win-computer-use / Opensky 的窗口元素编号定位。
失败时自动回退到现有 PowerShell 注册表路径模式。

环境变量开关:
  FEATURE_UIAUTOMATION=0  禁用 UIAutomation 层，所有请求直接返回 disabled
  UIA_SCAN_TIMEOUT_MS=500  单次控件树扫描超时（毫秒）
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from loguru import logger

FEATURE_FLAG = os.getenv("FEATURE_UIAUTOMATION", "1") == "1"
SCAN_TIMEOUT_MS = int(os.getenv("UIA_SCAN_TIMEOUT_MS", "500"))


def _available() -> bool:
    """pywinauto 是否可用 + 功能开关是否开启。"""
    if not FEATURE_FLAG:
        return False
    try:
        import pywinauto  # noqa: F401
        return True
    except ImportError:
        logger.warning("pywinauto 未安装，UIAutomation 层不可用")
        return False


def list_active_window_controls(
    max_depth: int = 8,
    max_controls: int = 80,
    timeout_ms: Optional[int] = None,
    with_rect: bool = False,
) -> Dict[str, Any]:
    """读取当前活动窗口的控件树，返回带编号的扁平列表。

    Args:
      with_rect: True 时每个控件多带一个 "rect": [left, top, right, bottom]（屏幕像素）。
                默认 False —— 保持既有调用方（电脑控制 / workflow）拿到的结构不变，
                也避免多打一次 COM 调用拖慢扫描。屏幕找字（find_on_screen）会传 True。

    Returns:
      {
        "ok": bool,
        "fallback": bool,      # True = UIAutomation 失败，已回退
        "window_title": str,
        "controls": [
          {"id": 1, "type": "Button", "name": "保存", "automation_id": "...", "depth": 2},
          ...
        ],
        "error": str | None,
      }
    """
    if not _available():
        return {"ok": False, "fallback": True, "window_title": "", "controls": [],
                "error": "UIAutomation disabled or pywinauto not installed"}

    timeout = (timeout_ms or SCAN_TIMEOUT_MS) / 1000.0
    start = time.time()
    try:
        import ctypes
        from pywinauto import Desktop
        # 用 Win32 API 获取前台窗口 HWND（pywinauto 没有直接的 get_active/UIA 方法）
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return {"ok": False, "fallback": True, "window_title": "", "controls": [],
                    "error": "No foreground window"}
        desktop = Desktop(backend="uia")
        win = desktop.window(handle=hwnd)
        title = win.window_text() or ""

        controls: List[Dict[str, Any]] = []
        counter = [0]

        def walk(elem, depth: int):
            if counter[0] >= max_controls or depth > max_depth:
                return
            elapsed = (time.time() - start)
            if elapsed > timeout:
                return  # 超时直接停止遍历，不抛异常
            try:
                ctrl_type = elem.element_info.control_type or ""
                ctrl_name = elem.element_info.name or ""
                ctrl_aid = elem.element_info.automation_id or ""
                item = {
                    "id": 0,
                    "type": ctrl_type,
                    "name": ctrl_name[:60],
                    "automation_id": ctrl_aid[:80],
                    "depth": depth,
                }
                if with_rect:
                    try:
                        r = elem.rectangle()
                        item["rect"] = [int(r.left), int(r.top), int(r.right), int(r.bottom)]
                    except Exception:
                        item["rect"] = None
                counter[0] += 1
                item["id"] = counter[0]
                controls.append(item)
                for child in elem.children():
                    walk(child, depth + 1)
            except Exception:
                pass

        walk(win, 0)
        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(f"UIAutomation 扫描完成: {len(controls)} 个控件, {elapsed_ms}ms, window='{title}'")
        return {
            "ok": True,
            "fallback": False,
            "window_title": title,
            "controls": controls,
            "error": None,
            "elapsed_ms": elapsed_ms,
        }
    except Exception as e:
        logger.warning(f"UIAutomation 扫描失败，回退到路径模式: {e}")
        return {
            "ok": False,
            "fallback": True,
            "window_title": "",
            "controls": [],
            "error": f"{type(e).__name__}: {e}",
        }


def click_control(
    control_id: Optional[int] = None,
    automation_id: Optional[str] = None,
    control_type: Optional[str] = None,
    name_contains: Optional[str] = None,
) -> Dict[str, Any]:
    """精准点击活动窗口中的一个控件。

    支持两种定位方式：
    - control_id: 用 list_active_window_controls 返回的编号直接点（O(1)）
    - automation_id / type + name: 二次扫描匹配

    Returns:
      {"ok": bool, "fallback": bool, "method": str, "error": str | None}
    """
    if not _available():
        return {"ok": False, "fallback": True, "method": "none",
                "error": "UIAutomation disabled"}

    start = time.time()
    try:
        import ctypes
        from pywinauto import Desktop
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return {"ok": False, "fallback": True, "method": "none",
                    "error": "No foreground window"}
        desktop = Desktop(backend="uia")
        win = desktop.window(handle=hwnd)

        target = None

        if control_id is not None:
            # 重新扫一遍找第 N 个控件（pywinauto 的控件对象不能序列化保存）
            flat: List[Any] = []
            stop = [False]

            def walk2(elem, _depth):
                if stop[0]: return
                flat.append(elem)
                if len(flat) >= control_id:
                    stop[0] = True
                    return
                for child in elem.children():
                    walk2(child, _depth + 1)

            walk2(win, 0)
            if len(flat) >= control_id:
                target = flat[control_id - 1]

        elif automation_id or control_type or name_contains:
            # 按属性匹配
            flat2: List[Any] = []

            def walk3(elem, _depth):
                flat2.append(elem)
                for child in elem.children():
                    walk3(child, _depth + 1)

            walk3(win, 0)
            for elem in flat2:
                ei = elem.element_info
                if automation_id and ei.automation_id != automation_id:
                    continue
                if control_type and ei.control_type != control_type:
                    continue
                if name_contains and name_contains not in (ei.name or ""):
                    continue
                target = elem
                break

        if target is None:
            return {"ok": False, "fallback": True, "method": "lookup",
                    "error": "控件未找到"}

        target.click_input()
        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(f"UIAutomation 点击成功: {elapsed_ms}ms")
        return {"ok": True, "fallback": False, "method": "click_input",
                "error": None, "elapsed_ms": elapsed_ms}

    except Exception as e:
        logger.warning(f"UIAutomation 点击失败，回退: {e}")
        return {"ok": False, "fallback": True, "method": "click",
                "error": f"{type(e).__name__}: {e}"}

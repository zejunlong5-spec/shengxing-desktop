"""NVDA 屏幕阅读器桥接。

让小伴的语音/状态播报可以走 NVDA 朗读——盲人用户若已在使用 NVDA，
就只用一个熟悉的声音、一套音量/语速设置，避免「小伴一个声音、NVDA 一个声音」
重叠打架；未运行 NVDA 的用户自动回退 edge-tts。

设计原则：**绝不因 NVDA 缺失/异常而崩溃**。所有失败都返回 False，由调用方回退。

用法（接入方，本模块暂未被调用，待前端/agent 接入）：
    from nvda_bridge import is_nvda_running, try_speak
    if not try_speak(text):          # NVDA 不可用时 False
        play_edge_tts_audio(text)    # 回退到原来的 TTS
"""

from __future__ import annotations

import ctypes
import os
import subprocess

from loguru import logger

_DLL = None        # ctypes.CDLL 实例或 None
_INIT = False      # 是否已尝试过加载（避免每次都扫盘/起子进程）


def _find_nvda_exe_dir() -> str | None:
    """通过 CIM 找正在运行的 nvda.exe 所在目录（含便携版），找不到返回 None。"""
    try:
        out = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "(Get-CimInstance Win32_Process -Filter \"name='nvda.exe'\").ExecutablePath",
            ],
            capture_output=True, text=True, timeout=5,
        )
        lines = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
        path = lines[0] if lines else ""
        if path and os.path.isfile(path):
            return os.path.dirname(path)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"nvda_bridge: 探测 nvda.exe 失败（忽略）: {e}")
    return None


def _candidate_dirs() -> list[str]:
    dirs: list[str] = []
    d = _find_nvda_exe_dir()
    if d:
        dirs.append(d)
    for p in (
        r"C:\Program Files (x86)\NVDA",
        r"C:\Program Files\NVDA",
        os.path.join(os.environ.get("APPDATA", ""), "nvda"),
    ):
        if p and os.path.isdir(p):
            dirs.append(p)
    return dirs


def _load_dll():
    """加载 nvdaControllerClient(64).dll 并声明 speakText 签名；失败返回 None。"""
    global _DLL, _INIT
    if _INIT:
        return _DLL
    _INIT = True

    is64 = ctypes.sizeof(ctypes.c_void_p) == 8
    names = (
        ["nvdaControllerClient64.dll", "nvdaControllerClient.dll"]
        if is64 else ["nvdaControllerClient.dll"]
    )
    for d in _candidate_dirs():
        for n in names:
            p = os.path.join(d, n)
            if not os.path.isfile(p):
                continue
            try:
                dll = ctypes.CDLL(p)
                dll.nvdaController_speakText.argtypes = [ctypes.c_wchar_p]
                dll.nvdaController_speakText.restype = ctypes.c_int
                if hasattr(dll, "nvdaController_cancelSpeech"):
                    dll.nvdaController_cancelSpeech.argtypes = []
                    dll.nvdaController_cancelSpeech.restype = ctypes.c_int
                _DLL = dll
                logger.info(f"nvda_bridge: 已加载控制器客户端 {p}")
                return _DLL
            except Exception as e:  # noqa: BLE001
                logger.warning(f"nvda_bridge: 加载 {p} 失败: {e}")
                _DLL = None
    logger.debug("nvda_bridge: 未找到 NVDA 控制器客户端，将回退自有 TTS")
    return None


def is_nvda_running() -> bool:
    """是否检测到可用的 NVDA（进程运行 + 控制器客户端 DLL 可加载）。"""
    return _load_dll() is not None


def try_speak(text: str) -> bool:
    """让 NVDA 朗读 text。成功（或已提交给 NVDA）返回 True；不可用返回 False。

    返回 False 时调用方应回退到 edge-tts 等自有 TTS。
    """
    if not text:
        return False
    dll = _load_dll()
    if dll is None:
        return False
    try:
        if hasattr(dll, "nvdaController_cancelSpeech"):
            dll.nvdaController_cancelSpeech()
        dll.nvdaController_speakText(text)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"nvda_bridge: speakText 调用失败: {e}")
        return False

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
import threading

from loguru import logger

_DLL = None        # ctypes.CDLL 实例或 None
_INIT = False      # 是否已尝试过加载（避免每次都扫盘/起子进程）
_LOCK = threading.RLock()
_CURRENT_KEY = None  # (owner, request_id)：旧窗口的迟到取消不能停掉新播报


def _find_nvda_exe_dir() -> str | None:
    """通过 ctypes 枚举进程找 nvda.exe 的可执行路径 —— 零 spawn，不弹黑窗口！

    之前用 subprocess.run(["powershell", ...]) 查 CIM，每次启动后端都弹一个
    powershell.exe 的黑窗口。改成 ctypes EnumProcesses + OpenProcess
    + QueryFullProcessImageNameW，完全零 spawn。
    """
    import ctypes as _ct
    from ctypes import wintypes as _wt
    try:
        kernel32 = _ct.WinDLL("kernel32", use_last_error=True)
        psapi = _ct.WinDLL("psapi", use_last_error=True)
        kernel32.OpenProcess.restype = _wt.HANDLE
        kernel32.QueryFullProcessImageNameW.restype = _wt.BOOL

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        arr = (_wt.DWORD * 4096)()
        cb = _wt.DWORD()
        if not psapi.EnumProcesses(_ct.byref(arr), _ct.sizeof(arr), _ct.byref(cb)):
            return None
        count = cb.value // _ct.sizeof(_wt.DWORD)
        for i in range(count):
            pid = arr[i]
            if pid in (0, 4):
                continue
            h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                continue
            try:
                nb = _ct.create_unicode_buffer(260)
                if psapi.GetModuleBaseNameW(h, None, nb, 260):
                    if nb.value.lower() != "nvda.exe":
                        continue
                    # 拿到路径
                    path_buf = _ct.create_unicode_buffer(512)
                    size = _wt.DWORD(512)
                    if kernel32.QueryFullProcessImageNameW(h, 0, path_buf, _ct.byref(size)):
                        return os.path.dirname(path_buf.value)
            finally:
                kernel32.CloseHandle(h)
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


def _controller_cancel(dll) -> bool:
    if dll is None or not hasattr(dll, "nvdaController_cancelSpeech"):
        return False
    try:
        return int(dll.nvdaController_cancelSpeech()) == 0
    except Exception as e:  # noqa: BLE001
        logger.debug(f"nvda_bridge: cancelSpeech 调用失败（忽略）: {e}")
        return False


def cancel_speech(owner: str | None = None, request_id: int | None = None) -> bool:
    """打断属于指定请求的 NVDA 朗读；无标识时仅用于兼容内部旧调用。

    NVDA 是系统级单通道。带 owner/request_id 时，若新请求已经接管，
    旧 renderer 迟到的取消必须无效。
    """
    global _CURRENT_KEY
    with _LOCK:
        key = (owner, request_id) if owner and request_id else None
        if key is not None and _CURRENT_KEY is not None and _CURRENT_KEY != key:
            return False
        cancelled = _controller_cancel(_load_dll())
        if key is None or _CURRENT_KEY == key:
            _CURRENT_KEY = None
        return cancelled


def release_speech(owner: str, request_id: int) -> bool:
    """请求自然结束后清除归属，不调用 cancel，避免误停其它 NVDA 内容。"""
    global _CURRENT_KEY
    with _LOCK:
        key = (owner, request_id)
        if _CURRENT_KEY != key:
            return False
        _CURRENT_KEY = None
        return True


def try_speak(text: str, owner: str | None = None, request_id: int | None = None) -> bool:
    """让 NVDA 朗读 text。成功（或已提交给 NVDA）返回 True；不可用返回 False。

    返回 False 时调用方应回退到 edge-tts 等自有 TTS。
    """
    global _CURRENT_KEY
    if not text:
        return False
    with _LOCK:
        dll = _load_dll()
        if dll is None:
            return False
        try:
            _controller_cancel(dll)
            dll.nvdaController_speakText(text)
            _CURRENT_KEY = (owner, request_id) if owner and request_id else None
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning(f"nvda_bridge: speakText 调用失败: {e}")
            return False

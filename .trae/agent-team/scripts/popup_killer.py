#!/usr/bin/env python3
"""弹窗自杀式守护 v2 —— 每秒扫描一次所有 conhost.exe / cmd.exe / powershell.exe / bash.exe / git.exe / node.exe

白名单（严格只放过这些）：
  ✅ parent 链里有 explorer.exe / svchost.exe / wininit.exe / services.exe / csrss.exe / dwm.exe / winlogon.exe / smss.exe / siserver.exe
  ✅ parent 链里有 Trae*.exe / VSCode.exe / Code.exe （IDE shell integration）
  ✅ parent 链里有 node.exe 且 node.exe 的 parent 是 Trae/IDE （Trae 的 Node 服务）
  ✅ parent 链里有 bash.exe 且 bash.exe 的 parent 是 Trae 的 NativeExtensionService
  ❌ 放过 pythonw.exe 的子进程（之前的 bug！pythonw spawn 的 git/cmd/bash 必须杀！）

这是最暴力但最有效的方案——不管谁 spawn 的黑窗口，1 秒内必被秒杀。
"""
import sys, os, time, ctypes, subprocess, datetime
from ctypes import wintypes

if sys.platform != "win32":
    sys.exit(0)

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
LOG = os.path.join(APPDATA, "popup_killer.log")

KERNEL32 = ctypes.WinDLL('kernel32', use_last_error=True)
KERNEL32.OpenProcess.restype = wintypes.HANDLE
PSAPI = ctypes.WinDLL('psapi', use_last_error=True)


def log(msg):
    try:
        os.makedirs(APPDATA, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n")
    except Exception: pass


def enum_all():
    """零 spawn 枚举所有进程：{pid: {'name': str, 'parent': int, 'path': str}}"""
    arr = (wintypes.DWORD * 4096)(); cb = wintypes.DWORD()
    if not PSAPI.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(cb)):
        return {}
    count = cb.value // ctypes.sizeof(wintypes.DWORD)
    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    poff = 40 if ptr_size == 8 else 16
    # 完整路径查询
    KERNEL32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                     wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    KERNEL32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    out = {}
    for i in range(count):
        pid = arr[i]
        if pid in (0, 4): continue
        h = KERNEL32.OpenProcess(0x1000 | 0x0010, False, pid)
        if not h: continue
        nb = ctypes.create_unicode_buffer(260)
        path_str = ""
        if PSAPI.GetModuleBaseNameW(h, None, nb, 260):
            n = nb.value
            pbi = ctypes.create_string_buffer(48)
            nt = ctypes.WinDLL('ntdll')
            nt.NtQueryInformationProcess(h, 0, pbi, 48, ctypes.byref(wintypes.DWORD()))
            pp = ctypes.cast(ctypes.addressof(pbi) + poff, ctypes.POINTER(wintypes.DWORD))[0]
            # 查完整路径（用 QueryFullProcessImageNameW）
            buf = ctypes.create_unicode_buffer(1024)
            sz = wintypes.DWORD(1024)
            if KERNEL32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                path_str = buf.value.lower()
            out[pid] = {'name': n.lower(), 'parent': pp, 'path': path_str}
        KERNEL32.CloseHandle(h)
    return out


# 严格白名单：这些进程在 parent 链里 → 放过
_SYSTEM_WHITELIST = {
    'explorer.exe', 'svchost.exe', 'wininit.exe', 'services.exe',
    'smss.exe', 'csrss.exe', 'winlogon.exe', 'dwm.exe', 'searchhost.exe',
    'sihost.exe', 'ctfmon.exe', 'fontdrvhost.exe', 'siserver.exe',
}
_IDE_WHITELIST_SUBSTR = ('trae', 'vscode', 'code', 'eclipse', 'jetbrains')  # Trae / VSCode 等 IDE
# python.exe 如果 exe 路径包含这些关键字 → 放过（声行后端、team_daemon、开发工具）
_PYTHON_PATH_WHITELIST = (
    'shengxing', 'timeplay', 'calendar_backend', 'agent-team',
    'python-runtime', '.venv', 'llama', 'llama.cpp', 'llama-cpp',
    'ollama', 'llama_factory', 'llama-factory', 'funasr',
    'uv\\python', 'cpython-3',  # uv 管理的解释器（声行 .venv 底层就是它，必须放过）
)
_CONSOLE_KILL_TARGETS = {
    'conhost.exe', 'cmd.exe', 'powershell.exe', 'pwsh.exe',
    'git.exe', 'ssh.exe', 'bash.exe', 'node.exe', 'wsl.exe', 'python.exe',
}


def trace_parent_chain(pid, by_pid, max_depth=8):
    """返回从 pid 往上 max_depth 层的进程名列表"""
    chain = []
    cur = pid
    for _ in range(max_depth):
        if cur == 0 or cur not in by_pid: break
        p = by_pid[cur]
        chain.append(p['name'])
        cur = p['parent']
    return chain


def is_whitelisted(pid, by_pid):
    """这个 pid 的 parent 链里有白名单进程吗？"""
    if pid not in by_pid: return True
    chain = trace_parent_chain(pid, by_pid)
    for n in chain:
        if n in _SYSTEM_WHITELIST:
            return True
        for sub in _IDE_WHITELIST_SUBSTR:
            if sub in n:
                return True
        # 放过声行自己（shengxing / 声行 Electron 应用）
        if 'shengxing' in n or '声' in n or n == 'electron.exe':
            return True
    return False


def kill_console_hosts():
    by_pid = enum_all()
    kills = 0
    # 我自己的 pid（popup_killer），放过自己 spawn 的 taskkill 的 conhost
    my_pid = os.getpid()
    for pid, p in by_pid.items():
        n = p['name']
        if n not in _CONSOLE_KILL_TARGETS:
            continue
        if is_whitelisted(pid, by_pid):
            continue
        # python.exe 路径白名单：如果 exe 路径包含声行/TimePlay/venv 等关键字 → 放过
        if n == 'python.exe' and p.get('path'):
            path_lower = p['path']
            skip = False
            for kw in _PYTHON_PATH_WHITELIST:
                if kw in path_lower:
                    skip = True
                    break
            if skip:
                continue
        # 放过我自己（pythonw.exe 本身）和直接子进程（taskkill 的 conhost）
        if pid == my_pid: continue
        parent_is_me = p.get('parent') == my_pid
        if parent_is_me: continue  # taskkill/cmd.exe 直接由我 spawn → 放过
        # 杀！
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=5,
                           creationflags=0x08000000)  # taskkill 自己也静默！
            chain_str = ' <- '.join(reversed(trace_parent_chain(pid, by_pid)[:4]))
            log(f"KILL: {chain_str}")
            kills += 1
        except Exception as e:
            log(f"ERR kill {pid}: {e}")
    return kills


def main():
    log("popup_killer v2 启动，严格模式：pythonw 子进程也杀")
    while True:
        try:
            kill_console_hosts()
        except Exception as e:
            log(f"loop err: {e}")
        time.sleep(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""弹窗自杀式守护 —— 每秒扫描一次所有 conhost.exe / cmd.exe / powershell.exe / bash.exe
发现任何非白名单的 console 宿主，立刻 kill（连进程树一起杀）。

白名单：
  - parent=explorer.exe / svchost.exe / wininit.exe / services.exe （系统）
  - parent=Trae*.exe  （Trae IDE）
  - parent=pythonw.exe 且是 声行后端 pid （声行自己的）
  - parent=bash.exe 链 parent=Trae  （Trae shell integration）
这是最暴力但最有效的方案——不管谁 spawn 的黑窗口，1 秒内必被秒杀。
"""
import sys, os, time, ctypes, struct, subprocess, datetime
from ctypes import wintypes

if sys.platform != "win32":
    sys.exit(0)

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
LOG = os.path.join(APPDATA, "popup_killer.log")
SEEN = set()  # 本轮已处理的 pid，避免重复杀

KERNEL32 = ctypes.WinDLL('kernel32', use_last_error=True)
KERNEL32.OpenProcess.restype = wintypes.HANDLE
KERNEL32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
PSAPI = ctypes.WinDLL('psapi', use_last_error=True)


def log(msg):
    try:
        os.makedirs(APPDATA, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n")
    except Exception: pass


def enum_all():
    """零 spawn 枚举所有进程：{pid: {'name': str, 'parent': int}}"""
    arr = (wintypes.DWORD * 4096)(); cb = wintypes.DWORD()
    if not PSAPI.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(cb)):
        return {}
    count = cb.value // ctypes.sizeof(wintypes.DWORD)
    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    poff = 40 if ptr_size == 8 else 16
    out = {}
    for i in range(count):
        pid = arr[i]
        if pid in (0, 4): continue
        h = KERNEL32.OpenProcess(0x1000 | 0x0010, False, pid)
        if not h: continue
        nb = ctypes.create_unicode_buffer(260)
        if PSAPI.GetModuleBaseNameW(h, None, nb, 260):
            n = nb.value
            pbi = ctypes.create_string_buffer(48)
            nt = ctypes.WinDLL('ntdll')
            nt.NtQueryInformationProcess(h, 0, pbi, 48, ctypes.byref(wintypes.DWORD()))
            pp = ctypes.cast(ctypes.addressof(pbi) + poff, ctypes.POINTER(wintypes.DWORD))[0]
            out[pid] = {'name': n.lower(), 'parent': pp}
        KERNEL32.CloseHandle(h)
    return out


def is_whitelisted(pid, by_pid, depth=0):
    """递归向上走 parent 链，看是不是白名单"""
    if depth > 6: return True  # 太深就保守放过
    if pid == 0 or pid not in by_pid: return True
    p = by_pid[pid]
    n = p['name'].lower()
    # 系统白名单（最高优先级）
    if n in ('explorer.exe', 'svchost.exe', 'wininit.exe', 'services.exe',
             'smss.exe', 'csrss.exe', 'winlogon.exe', 'dwm.exe', 'searchhost.exe',
             'sihost.exe', 'ctfmon.exe', 'fontdrvhost.exe', 'fontdrvhost.exe'):
        return True
    # Trae
    if 'trae' in n: return True
    # 声行自己（pythonw.exe 后端）
    if n == 'pythonw.exe': return True  # 所有 pythonw 都放过（它们是 GUI 子系统）
    # 声行.exe 主进程
    if '声行' in n or 'shengxing' in n: return True
    # bash.exe 如果 parent 是 pythonw → 可能是声行后端带的
    if n in ('conhost.exe', 'bash.exe', 'msys2.exe'):
        return is_whitelisted(p['parent'], by_pid, depth + 1)
    # 其他 console 宿主（cmd/powershell/git/node/ssh）——往上查 1 层
    if n in ('cmd.exe', 'powershell.exe', 'pwsh.exe', 'git.exe', 'ssh.exe', 'node.exe',
             'wsl.exe', 'bash.exe', 'conhost.exe'):
        return is_whitelisted(p['parent'], by_pid, depth + 1)
    return True  # 未知进程保守放过


def kill_console_hosts():
    by_pid = enum_all()
    kills = 0
    for pid, p in by_pid.items():
        n = p['name'].lower()
        # 只杀 CONSOLE 子系统的宿主：conhost 是窗口，cmd/powershell/git/bash 是执行者
        if n not in ('conhost.exe', 'cmd.exe', 'powershell.exe', 'pwsh.exe', 'git.exe',
                     'ssh.exe', 'bash.exe', 'node.exe', 'wsl.exe'):
            continue
        if pid in SEEN: continue
        if is_whitelisted(pid, by_pid):
            continue
        # 杀！
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=5,
                           creationflags=0x08000000)
            chain = f"{n}(pid={pid})"
            cur = p['parent']; d = 0
            while cur and d < 4 and cur in by_pid:
                chain += f" <- {by_pid[cur]['name']}(pid={cur})"
                cur = by_pid[cur]['parent']; d += 1
            log(f"KILL: {chain}")
            SEEN.add(pid)
            kills += 1
        except Exception: pass
    # 每 30 秒清空 SEEN（pid 会被重用）
    if len(SEEN) > 2000:
        SEEN.clear()
    return kills


def main():
    log("popup_killer 启动，每秒扫描")
    while True:
        try:
            kill_console_hosts()
        except Exception as e:
            log(f"err: {e}")
        time.sleep(1)


if __name__ == "__main__":
    main()

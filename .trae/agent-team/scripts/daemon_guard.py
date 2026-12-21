#!/usr/bin/env python3
"""声行 AgentTeam 守护自愈

检查 team_daemon.py 是否存活，死了就重新拉起（分离进程）。
由 Windows 计划任务 ShengXingTeamDaemonGuard 每 5 分钟调用一次。
"""
import os, sys, subprocess, datetime, ctypes
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
PIDFILE = os.path.join(APPDATA, "team_daemon.pid")
LOG = os.path.join(APPDATA, "team_daemon_guard.log")
DAEMON = os.path.join(HERE, "team_daemon.py")


def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def alive(pid):
    """PID 是否为活着的守护（pythonw.exe）—— 零 spawn（ctypes）"""
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        h = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
        if not h:
            return False
        nb = ctypes.create_unicode_buffer(260)
        name = ""
        try:
            if psapi.GetModuleBaseNameW(h, None, nb, 260):
                name = nb.value.lower()
        finally:
            kernel32.CloseHandle(h)
        return name == "pythonw.exe"
    except Exception:
        return False


def main():
    pid = None
    if os.path.exists(PIDFILE):
        try:
            pid = int(open(PIDFILE).read().strip())
        except Exception:
            pid = None
    if pid and alive(pid):
        return  # 存活，静默返回

    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([pyw, DAEMON, "--daemon"],
                     creationflags=flags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log(f"守护进程不在运行（旧 pid={pid}），已重新拉起")


if __name__ == "__main__":
    main()

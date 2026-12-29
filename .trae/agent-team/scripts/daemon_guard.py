#!/usr/bin/env python3
"""声行 AgentTeam 守护自愈

检查守护进程是否存活，死了就重新拉起（分离进程、不弹窗）。
由 Windows 计划任务 ShengXingTeamDaemonGuard 每 5 分钟调用一次。

2026-12-29 修两个真问题：
  1. 原来只会拉起 `team_daemon.py`——但火绒会把 .trae 下的这个文件删掉，
     源码实际存成 `team_daemon_run.src` + `launch_team.src`（启动器读入 exec）。
     于是守护「确定死了 → 重新拉起」拉的是一个不存在的文件，自愈等于摆设。
     现在优先用 .py，没有就用 .src 启动器。
  2. 原来只看进程在不在。进程活着但卡死（状态文件半小时不更新）时永远不处理。
     现在超过 STALE_MINUTES 分钟没更新就判定卡死，重启一次并记日志。
"""
import ctypes
import datetime
import os
import subprocess
import sys
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
PIDFILE = os.path.join(APPDATA, "team_daemon.pid")
STATE = os.path.join(APPDATA, "team_live_status.json")
LOG = os.path.join(APPDATA, "team_daemon_guard.log")
DAEMON = os.path.join(HERE, "team_daemon.py")
LAUNCHER = os.path.join(HERE, "launch_team.src")
STALE_MINUTES = 30


def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def daemon_script():
    """守护脚本路径：优先真 .py，被杀软删了就用 .src 启动器。"""
    if os.path.exists(DAEMON):
        return DAEMON
    if os.path.exists(LAUNCHER):
        return LAUNCHER
    return None


def alive(pid):
    """PID 是否为活着的守护（pythonw.exe）—— 零 spawn（ctypes）

    返回值:
      True  → 活着（pythonw.exe）
      False → 确定死了（PID 不存在 或 不是 pythonw.exe）
      None  → 不确定（AccessDenied，可能是权限问题）
    """
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetLastError.restype = wintypes.DWORD
        h = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # PROCESS_QUERY_LIMITED
        err = kernel32.GetLastError()
        if not h:
            if err == 5:
                return None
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
        return None


def state_age_minutes():
    """状态文件多久没更新了（没有文件返回 None）。"""
    try:
        mtime = os.path.getmtime(STATE)
    except Exception:
        return None
    return (datetime.datetime.now().timestamp() - mtime) / 60.0


def spawn(script):
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([pyw, script, "--daemon"],
                     creationflags=flags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def kill(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=20)
    except Exception as e:
        log(f"taskkill 失败 pid={pid}: {e}")


def main():
    pid = None
    if os.path.exists(PIDFILE):
        try:
            pid = int(open(PIDFILE).read().strip())
        except Exception:
            pid = None

    script = daemon_script()
    if script is None:
        log(f"找不到守护脚本（{DAEMON} 和 {LAUNCHER} 都不在），自愈无能为力")
        return

    alive_result = alive(pid) if pid else False

    if alive_result is True:
        age = state_age_minutes()
        if age is not None and age > STALE_MINUTES:
            log(f"守护进程 pid={pid} 活着但状态 {age:.0f} 分钟没更新，判定卡死，重启一次")
            kill(pid)
            spawn(script)
            log(f"已重启守护（脚本 {os.path.basename(script)}）")
        return  # 正常活着，静默返回

    if alive_result is None and pid:
        log(f"守护状态不确定（AccessDenied pid={pid}），保守不拉新守护")
        return

    spawn(script)
    log(f"守护进程不在运行（旧 pid={pid}），已重新拉起（脚本 {os.path.basename(script)}）")


if __name__ == "__main__":
    main()

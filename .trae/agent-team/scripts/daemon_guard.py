#!/usr/bin/env python3
"""声行 AgentTeam 守护自愈

检查 team_daemon.py 是否存活，死了就重新拉起（分离进程）。
由 Windows 计划任务 ShengXingTeamDaemonGuard 每 5 分钟调用一次。
"""
import os, sys, subprocess, datetime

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
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"],
                             capture_output=True, text=True, errors="ignore",
                             timeout=8).stdout
        return str(pid) in out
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

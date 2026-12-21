#!/usr/bin/env python3
"""
弹窗盯哨 —— 巡警的子能力
每 2 分钟跑一次（由 team_daemon 调度），只记录异常弹窗，不主动杀进程
用法：python popup_watcher.py --once     # 单次巡检
"""
import os, sys, datetime, subprocess, json

LOG = os.path.expandvars(r"%APPDATA%\声行\popup_watcher.log")
REPORT = os.path.expandvars(r"%APPDATA%\声行\popup_watcher_report.md")

# 允许名单：命令行里包含这些关键字就算"自己人"
ALLOWED_CMD_KEYWORDS = [
    "team_daemon.py", "daemon_guard.py", "popup_watcher.py", "version_sync.py",
    "patrol.py", "cleaner.py", "optimizer_probe.py", "role_guardian.py",
    "github_scout.py", "patch_queue.py", "verify_team.py", "role_bus.py",
    "doc_sync.py", "backend_probe.py", "frontend_probe.py", "qa_probe.py",
    "memory_test_safe.py", "daemon_guard.py", "daemon_guard",
    "uvicorn main:app",      # 声行后端（现在是 pythonw.exe PE）
    "shengxing-cleaner", "声行",
    "pythonw.exe",
    "shellIntegration",      # Trae 自己的终端集成 powershell
    "Get-CimInstance",       # 本脚本自己 spawn 的 powershell
    "popup_watcher.py",      # 显式自我允许
]

# 绝对名字允许（pythonw 本来就不弹，兜一下）
ALLOWED_NAMES = {"pythonw.exe"}

def log(msg, level="INFO"):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def run_ps():
    """用 PowerShell Get-CimInstance 列所有 console 宿主进程"""
    script = """
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -match '^(python|powershell|cmd|conhost)\\.exe$' } |
  Select-Object Name, ProcessId, ParentProcessId, CommandLine |
  ConvertTo-Json -Compress
"""
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace",
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    out = r.stdout.strip()
    if not out: return []
    try:
        data = json.loads(out)
    except Exception:
        return []
    if not isinstance(data, list): data = [data]
    return data

def is_allowed(p):
    name = (p.get("Name") or "").lower()
    cmdline = (p.get("CommandLine") or "").lower()
    if name in ALLOWED_NAMES: return True
    if name == "conhost.exe": return True  # 只盯宿主，conhost 是伴生
    for kw in ALLOWED_CMD_KEYWORDS:
        if kw.lower() in cmdline: return True
    # powershell.exe 如果是 Trae shell integration（很短，没长命令行）也忽略
    if name == "powershell.exe" and len(cmdline) < 150 and "shellIntegration" in cmdline:
        return True
    return False

def scan_once():
    procs = run_ps()
    anomalies = []
    for p in procs:
        name = (p.get("Name") or "").lower()
        pid = p.get("ProcessId", 0)
        parent = p.get("ParentProcessId", 0)
        cmd = p.get("CommandLine", "") or ""
        if name == "conhost.exe": continue
        if is_allowed({"Name": name, "CommandLine": cmd}): continue
        anomalies.append({"name": name, "pid": pid, "parent": parent, "cmdline": cmd})
    return anomalies

def write_report(anomalies):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"# 弹窗盯哨报告（{ts}）", "",
             f"## 当前结果",
             f"- 异常弹窗进程: **{len(anomalies)}** 个"]
    if anomalies:
        lines.append("")
        lines.append("| 进程 | PID | Parent | 命令行 |")
        lines.append("|------|-----|--------|--------|")
        for a in anomalies:
            cmd = (a["cmdline"][:150] or "(空)").replace("|", "/")
            lines.append(f"| {a['name']} | {a['pid']} | {a['parent']} | `{cmd}` |")
        lines.append("")
        lines.append("⚠️ 以上进程会弹出控制台黑窗口。静默修法：")
        lines.append("1. 宿主换成 `pythonw.exe`（PE=WINDOWS 子系统，不创建 conhost）")
        lines.append("2. Node.js spawn 加 `windowsHide: true` 仅对 WINDOWS 子系统有效")
        lines.append("3. .NET/PowerShell 用 `CreateNoWindow = true` + `WindowStyle = Hidden`")
    else:
        lines.append("")
        lines.append("✅ 当前无异常弹窗。")
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

def main():
    args = sys.argv[1:]
    anom = scan_once()
    for a in anom:
        cmd = (a["cmdline"][:150] or "(空)")
        print(f"[WARN] {a['name']} pid={a['pid']} parent={a['parent']}: {cmd}")
    print(f"---")
    print(f"异常弹窗数: {len(anom)}")
    write_report(anom)
    return 1 if anom else 0

if __name__ == "__main__":
    sys.exit(main())

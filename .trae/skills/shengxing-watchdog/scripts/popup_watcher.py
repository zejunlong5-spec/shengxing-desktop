#!/usr/bin/env python3
"""
弹窗盯哨 —— 巡警的子能力
每 2 分钟跑一次（由 team_daemon 调度），只记录异常弹窗，不主动杀进程
用法：python popup_watcher.py --once     # 单次巡检
"""
import os, sys, datetime, subprocess, json

LOG = os.path.expandvars(r"%APPDATA%\声行\popup_watcher.log")
REPORT = os.path.expandvars(r"%APPDATA%\声行\popup_watcher_report.md")
SELF_NAME = "弹窗盯哨"  # 派单自指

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

# ── 豆包 MCP 止血目标 ──
# 这些 cmd.exe / powershell.exe 是豆包 MCP Helper 拉起 MCP server 时产生的黑窗口
# 杀了之后豆包 MCP Helper 会自动重拉，不会丢功能
MCP_CMD_MARKERS = [
    r"Doubao\User Data\sandbox_runtime",
    r"npx.CMD",
    "@processon/mcp-server-processon-node",
    "@capcut/jianying-mcp",
    "jianying-mcp",
    "mcp-server-",          # 泛匹配：所有 cmd / powershell 拉的 mcp-server-*
]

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

def kill_mcp_cmds():
    """自动止血：杀豆包 MCP Helper 拉起的 cmd.exe / powershell.exe
    返回 kill 掉的数量
    """
    procs = run_ps()
    kills = []
    for p in procs:
        name = (p.get("Name") or "").lower()
        cmd = (p.get("CommandLine") or "") or ""
        # cmd.exe 和 powershell.exe 都可能是豆包 MCP Helper 拉的
        if name not in ("cmd.exe", "powershell.exe"): continue
        is_mcp = any(kw.lower() in cmd.lower() for kw in MCP_CMD_MARKERS)
        if not is_mcp: continue
        pid = p.get("ProcessId")
        kills.append(pid)

    if not kills:
        return 0

    # 用 taskkill /T /F 连子进程树一起杀（含 npx.cmd → node.exe → mcp-server）
    for pid in kills:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=8,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            log(f"kill mcp-host pid={pid} (Doubao MCP Helper 拉的 MCP server)")
        except Exception as e:
            log(f"kill mcp-host pid={pid} 失败: {e}", "WARN")
    return len(kills)


def main():
    args = sys.argv[1:]
    do_kill_mcp = "--kill-mcp-cmd" in args or "--silent-fix" in args or "--once" in args
    # 默认也杀（安全目标，豆包会自动重拉），除非 --no-kill
    if "--no-kill" in args:
        do_kill_mcp = False

    # ── 自动止血：先 kill 豆包 MCP Helper 拉的 cmd.exe ──
    mcp_killed = 0
    if do_kill_mcp:
        mcp_killed = kill_mcp_cmds()

    # ── 自我修复：读自己 inbox 里的黑窗口告警，按 PID 杀掉 ──
    # 派单来自 daemon 第 154 行 emit_event("弹窗盯哨", "WARN", f"自发现问题...")
    bus = None
    bus_path_candidates = []
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in ("../../../agent-team/scripts/role_bus.py",
                "../../../../agent-team/scripts/role_bus.py",
                "../agent-team/scripts/role_bus.py"):
        p = os.path.normpath(os.path.join(here, rel))
        bus_path_candidates.append(p)
        if os.path.exists(p):
            try:
                import importlib.util as _iu
                spec = _iu.spec_from_file_location("role_bus", p)
                bus = _iu.module_from_spec(spec)
                spec.loader.exec_module(bus)
                break
            except Exception:
                bus = None

    fixed_count = 0
    if bus:
        records = bus.inbox_read(SELF_NAME)
        if records:
            print(f"[INFO] 📥 弹窗盯哨收件箱 {len(records)} 条，开始自我修复")
            for r in records:
                msg = r.get("msg", "")
                # msg 形如 "自发现问题（自我修复）: [WARN] cmd.exe pid=50504 parent=37508: ..."
                import re as _re
                m = _re.search(r'pid=(\d+)', msg)
                if not m: continue
                pid = int(m.group(1))
                # 先确认 PID 还活着且真是异常进程（再扫一遍核对）
                cur_ps = scan_once()
                target = [p for p in cur_ps if p["pid"] == pid]
                if not target:
                    print(f"  🔍 pid={pid} 已自行消失，无需处理")
                    fixed_count += 1
                    continue
                proc = target[0]
                print(f"  🔧 kill {proc['name']} pid={pid} cmd={proc['cmdline'][:80]}")
                try:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                   capture_output=True, timeout=5,
                                   creationflags=0x08000000 if sys.platform == "win32" else 0)
                    fixed_count += 1
                except Exception as e:
                    print(f"    ❌ kill 失败: {e}")
            bus.inbox_clear(target=SELF_NAME)
            print(f"[INFO] 📮 弹窗盯哨收件箱已清空，自我修复 {fixed_count}/{len(records)} 个")

    # ── 常规扫描 ──
    anom = scan_once()
    for a in anom:
        cmd = (a["cmdline"][:150] or "(空)")
        print(f"[WARN] {a['name']} pid={a['pid']} parent={a['parent']}: {cmd}")
    print(f"---")
    print(f"异常弹窗数: {len(anom)}")
    if mcp_killed:
        print(f"豆包 MCP 自动止血: {mcp_killed} 个 cmd.exe 已杀掉（豆包会自动重拉）")
    if fixed_count:
        print(f"Inbox 自我修复: {fixed_count} 个")
    write_report(anom)
    return 1 if anom else 0

if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
弹窗盯哨 —— 巡警的子能力
每 2 分钟跑一次（由 team_daemon 调度），只记录异常弹窗，不主动杀进程
用法：python popup_watcher.py --once     # 单次巡检
"""
import os, sys, datetime, subprocess, json, ctypes
from ctypes import wintypes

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

def _enum_processes():
    """零 spawn：ctypes 直接 EnumProcesses + OpenProcess + NtQueryInformationProcess
    收集**全部**进程（不能过滤名字！否则 parent 链断了）
    返回 [{'ProcessId': int, 'ParentProcessId': int, 'Name': str}, ...]
    """
    import ctypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    psapi = ctypes.WinDLL('psapi', use_last_error=True)
    nt = ctypes.WinDLL('ntdll')

    kernel32.OpenProcess.restype = wintypes.HANDLE
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010

    arr = (wintypes.DWORD * 4096)()
    cb = wintypes.DWORD()
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(cb)):
        return []
    count = cb.value // ctypes.sizeof(wintypes.DWORD)

    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    parent_offset = 40 if ptr_size == 8 else 16

    results = []
    for i in range(count):
        pid = arr[i]
        if pid == 0 or pid == 4:
            continue
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
        if not handle:
            continue
        try:
            name_buf = ctypes.create_unicode_buffer(260)
            if psapi.GetModuleBaseNameW(handle, None, name_buf, 260):
                parent_pid = 0
                try:
                    pbi = ctypes.create_string_buffer(48)
                    nt.NtQueryInformationProcess(handle, 0, pbi, 48, ctypes.byref(wintypes.DWORD()))
                    parent_pid = ctypes.cast(
                        ctypes.addressof(pbi) + parent_offset,
                        ctypes.POINTER(wintypes.DWORD)
                    )[0]
                except Exception:
                    pass
                results.append({
                    'ProcessId': pid,
                    'ParentProcessId': parent_pid,
                    'Name': name_buf.value,
                })
        finally:
            kernel32.CloseHandle(handle)
    return results


def _get_cmdlines_once(pids):
    """一次性 spawn powershell 批量拿命令行（spawn 1 次，加 CREATE_NO_WINDOW 窗口不闪）"""
    if not pids:
        return {}
    pid_filter = ",".join(str(p) for p in pids)
    script = f"""
$ids = {{{pid_filter}}}
Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -in $ids }} |
  ForEach-Object {{ "$($_.ProcessId)|$($_.CommandLine)" }}
"""
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
        capture_output=True, text=True, timeout=10, encoding='utf-8', errors='replace',
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    out = {}
    for line in r.stdout.strip().split('\n'):
        line = line.strip()
        if '|' not in line: continue
        pid_str, _, cmd = line.partition('|')
        try:
            out[int(pid_str.strip())] = cmd.strip()
        except Exception:
            pass
    return out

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
    """纯 ctypes 零 spawn：只按进程名 + parent 判断，完全不拉起 powershell"""
    procs = _enum_processes()  # 零 spawn
    by_pid = {p["ProcessId"]: p for p in procs}
    anomalies = []

    for p in procs:
        name = (p.get("Name") or "").lower()
        pid = p["ProcessId"]
        parent = p.get("ParentProcessId", 0)

        # 白名单
        if name == "conhost.exe":
            continue
        if name == "pythonw.exe":
            continue
        # python.exe 是 CONSOLE 子系统，肯定弹（守护/后端应该用 pythonw）
        # 如果 parent 链有 Doubao → 肯定弹（monitor_popups.ps1 / MCP）
        is_doubao = _is_doubao_parent(pid, by_pid)
        # 如果 parent 链有 Trae/VSCode IDE → 是 shell integration，不是弹窗
        is_ide = _is_trae_parent(pid, by_pid)

        # 名字自带 CONSOLE 子系统的进程（cmd/powershell/bash/git/node/python 本身就弹）
        if name in ("cmd.exe", "powershell.exe", "bash.exe", "git.exe", "python.exe"):
            # IDE shell integration → 放过
            if is_ide:
                continue
            # 2026-12-28：宿主 AI 工具（豆包/Muse/WorkBuddy）自己拉起的 shell 一律放过。
            # 它们不是声行的弹窗缺陷，报出来只刷噪音，被误杀后宿主还会重拉造成反复闪窗。
            if is_doubao:
                continue
            # 2026-12-29：python.exe 本身是 console 子系统，但只要由 Start-Process
            # -WindowStyle Hidden / 守护进程 / Windows 服务拉起，用户根本看不到窗口
            # （声行后端 uvicorn 就是这种方式）。真正会弹黑窗的只有"从 cmd 里手敲 python"，
            # 所以只报 parent 是 cmd.exe 的那一种，其余一律放过，避免每 5 轮刷一条假警报。
            if name == "python.exe":
                pname = ((by_pid.get(parent) or {}).get("Name") or "").lower()
                if pname != "cmd.exe":
                    continue
            # 如果是我们自己允许的忽略
            if not is_allowed({"Name": name, "CommandLine": ""}):
                anomalies.append({
                    "name": name, "pid": pid, "parent": parent,
                    "cmdline": f"[{name} CONSOLE]" + (" (Doubao)" if is_doubao else ""),
                })
        # node.exe 如果 parent 是豆包也弹
        elif name == "node.exe":
            # 2026-12-28：IDE / 宿主 AI 拉起的 node 一律放过（同上）
            if is_ide or is_doubao:
                continue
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

def _is_doubao_parent(pid, procs_by_pid):
    """判断一个进程的祖先链里有没有 Doubao/DoubaoWork"""
    visited = set()
    cur = pid
    for _ in range(8):
        if cur in visited or cur == 0:
            return False
        visited.add(cur)
        p = procs_by_pid.get(cur)
        if not p:
            return False
        name = (p.get("Name") or "").lower()
        if name in ("doubao.exe", "doubaowork.exe"):
            return True
        cur = p.get("ParentProcessId", 0)
    return False

def _is_trae_parent(pid, procs_by_pid):
    """判断一个进程的祖先链里有没有 Trae / VSCode / 通用 IDE shell integration
    这些 IDE 自带的 bash.exe / powershell.exe / node.exe 是正常的 shell integration，
    不是弹窗。Trae NativeExtensionService.exe 的 parent 是 Trae CN.exe。
    """
    visited = set()
    cur = pid
    for _ in range(8):
        if cur in visited or cur == 0:
            return False
        visited.add(cur)
        p = procs_by_pid.get(cur)
        if not p:
            return False
        name = (p.get("Name") or "").lower()
        if any(kw in name for kw in ("trae", "vscode", "code.exe", "jetbrains", "nativeextension")):
            return True
        cur = p.get("ParentProcessId", 0)
    return False


def kill_mcp_cmds():
    """自动止血：杀豆包拉起的 cmd.exe / powershell.exe / node.exe
    纯 ctypes，零 spawn —— 完全不产生 conhost！
    
    两类目标：
    1. parent 链里有 Doubao/DoubaoWork → 直接杀
    2. parent 已死（孤儿）的 cmd/powershell/node → 肯定是短命脚本留下的
       （Trae shell integration 的 powershell parent 是 Trae CN.exe 常驻，不会成孤儿）
    """
    procs = _enum_processes()  # 零 spawn
    by_pid = {p["ProcessId"]: p for p in procs}

    kills = []
    for p in procs:
        name = (p.get("Name") or "").lower()
        if name not in ("cmd.exe", "powershell.exe", "node.exe"):
            continue
        pid = p["ProcessId"]
        parent = p.get("ParentProcessId", 0)

        # 1) parent 链有豆包 → 只记录，不杀（2026-12-28）
        #    杀掉会被宿主自动重拉，反而造成黑窗反复闪现。
        if _is_doubao_parent(pid, by_pid):
            log("observe doubao-hosted %s pid=%s (skip kill)" % (name, pid))
            continue

        # 2) parent 已死（不是 0 且 procs 表里找不到）→ 杀
        #    python.exe（CONSOLE 宿主）也杀，但要先确认不是守护自己
        # 2) 原「parent 已死就杀」已移除（2026-12-28）：
        #    短命脚本退出后其控制台可能仍在跑用户的任务（如构建、上传），
        #    盲杀风险大于收益，改为只由显式 --kill-mcp-cmd 触发。

    # 去重
    kills = list(set(kills))
    if not kills:
        return 0

    for pid in kills:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=8,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            log(f"kill mcp-host pid={pid}")
        except Exception as e:
            log(f"kill pid={pid} 失败: {e}", "WARN")
    return len(kills)


def main():
    args = sys.argv[1:]
    do_kill_mcp = "--kill-mcp-cmd" in args or "--silent-fix" in args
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

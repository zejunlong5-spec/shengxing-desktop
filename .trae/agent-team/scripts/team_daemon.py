#!/usr/bin/env python3
"""声行 AgentTeam 实时协作守护进程
每轮（默认 60s）由经理牵头巡检，按周期调度各角色脚本，异常自动派单到角色收件箱。
用法:
  python team_daemon.py --daemon            # 常驻后台
  python team_daemon.py --once              # 只跑一轮
  python team_daemon.py --status            # 查看实时状态
  python team_daemon.py --stop              # 停止后台进程
"""
import os, sys, time, json, subprocess, datetime, urllib.request, socket, ctypes
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_TEAM = os.path.dirname(HERE)
TRAE = os.path.dirname(AGENT_TEAM)
SKILLS = os.path.join(TRAE, "skills")
APPDATA = os.path.expandvars(r"%APPDATA%\声行")

STATE = os.path.join(APPDATA, "team_live_status.json")
STATE_MD = os.path.join(APPDATA, "team_live_status.md")
EVENTS = os.path.join(APPDATA, "team_events.jsonl")
INBOX_DIR = os.path.join(APPDATA, "role_inbox")
PIDFILE = os.path.join(APPDATA, "team_daemon.pid")
LOG = os.path.join(APPDATA, "team_daemon.log")
PY = sys.executable

# 后台子进程一律静默：Windows 上优先 pythonw.exe，Linux 保持 python
def _silent_python():
    global PY
    if sys.platform == "win32":
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if os.path.exists(pyw):
            PY = pyw
    return PY

PY = _silent_python()

# Windows 无窗口创建标志
CREATE_NO_WINDOW = 0x08000000

ROUND_INTERVAL = 60
DEEP_ROLES = [
    ("语音体验官", os.path.join(SKILLS, "shengxing-voice-check", "scripts", "voice_check.py")),
    ("安全审计师", os.path.join(SKILLS, "shengxing-security-audit", "scripts", "security_audit.py")),
    ("发布管理员", os.path.join(SKILLS, "shengxing-release-manager", "scripts", "release_check.py")),
    ("文档管理员", os.path.join(SKILLS, "shengxing-docs-curator", "scripts", "docs_audit.py")),
    ("AI训练师", os.path.join(SKILLS, "shengxing-ai-trainer", "scripts", "trainer_status.py")),
    ("记忆训练师", os.path.join(SKILLS, "shengxing-memory-trainer", "scripts", "memory_trainer.py")),
    ("经理看板", os.path.join(SKILLS, "shengxing-team-manager", "scripts", "team_status.py")),
    ("优化师巡检", os.path.join(AGENT_TEAM, "scripts", "optimizer_probe.py")),
]
BACKEND_PROBE = os.path.join(SKILLS, "shengxing-runtime-check", "scripts", "backend_probe.py")
FRONTEND_PROBE = os.path.join(SKILLS, "shengxing-build-verify", "scripts", "frontend_probe.py")
QA_PROBE = os.path.join(SKILLS, "shengxing-rebuild-smoke-test", "scripts", "qa_probe.py")
OPTIMIZER_PROBE = os.path.join(AGENT_TEAM, "scripts", "optimizer_probe.py")
TRAIN_TEST = os.path.join(SKILLS, "shengxing-query-train", "scripts", "train_test.py")
FLIGHT_TEST = os.path.join(SKILLS, "shengxing-query-flight", "scripts", "flight_test.py")
MEMORY_TEST = os.path.join(SKILLS, "shengxing-memory-integrity", "scripts", "memory_test_safe.py")

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# ── 零 spawn 的进程枚举（ctypes 直接调 Windows API，不拉起任何 console 程序）──
def _ctypes_enum(target_names):
    """返回 {pid: {'parent': parent_pid, 'name': name}} 只包含 target_names 里的"""
    out = {}
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        arr = (wintypes.DWORD * 4096)()
        cb = wintypes.DWORD()
        if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(cb)):
            return out
        count = cb.value // ctypes.sizeof(wintypes.DWORD)
        ptr_size = ctypes.sizeof(ctypes.c_void_p)
        parent_offset = 40 if ptr_size == 8 else 16
        PROCESS_QUERY_LIMITED = 0x1000 | 0x0010
        nt = ctypes.WinDLL('ntdll', use_last_error=True)
        for i in range(count):
            pid = arr[i]
            if pid in (0, 4): continue
            h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, pid)
            if not h: continue
            nb = ctypes.create_unicode_buffer(260)
            name = ""
            pp = 0
            try:
                if psapi.GetModuleBaseNameW(h, None, nb, 260):
                    name = nb.value
                    if name.lower() in target_names:
                        pbi = ctypes.create_string_buffer(48)
                        n = wintypes.DWORD()
                        if nt.NtQueryInformationProcess(h, 0, pbi, 48, ctypes.byref(n)) == 0:
                            pp = ctypes.cast(
                                ctypes.addressof(pbi) + parent_offset,
                                ctypes.POINTER(wintypes.DWORD)
                            )[0]
                        out[pid] = {'parent': pp, 'name': name}
            finally:
                kernel32.CloseHandle(h)
    except Exception:
        pass
    return out


def kill_doubao_console():
    """零 spawn 止血：杀豆包 MCP Helper 拉起的 cmd.exe / powershell.exe / node.exe
    每轮守护都跑（1ms 完成，守护本身 pythonw.exe，完全静默）
    """
    by_pid = _ctypes_enum({'doubao.exe', 'doubaowork.exe',
                           'cmd.exe', 'powershell.exe', 'node.exe'})
    doubao_pids = {pid for pid, v in by_pid.items() if v['name'].lower() in ('doubao.exe', 'doubaowork.exe')}
    if not doubao_pids:
        return 0  # 豆包没跑，省得跑 taskkill

    # 找 parent 链里有豆包的
    def is_doubao_chain(pid, visited=None):
        if visited is None: visited = set()
        if pid in visited or pid == 0 or pid not in by_pid: return False
        visited.add(pid)
        if pid in doubao_pids: return True
        return is_doubao_chain(by_pid[pid]['parent'], visited)

    kills = [pid for pid, v in by_pid.items()
             if v['name'].lower() in ('cmd.exe', 'powershell.exe', 'node.exe')
             and is_doubao_chain(pid)]
    if not kills:
        return 0

    for pid in kills:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=6,
                           creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass
    return len(kills)

def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{now()}] {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line)

def run_py(path, args=(), timeout=90):
    """静默运行角色脚本，不弹终端窗口"""
    if not os.path.exists(path):
        return 1, f"脚本不存在: {path}"
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        creationflags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run([PY, path] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env,
                           creationflags=creationflags)
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out
    except Exception as e:
        return 1, str(e)

def emit_event(target, severity, msg):
    os.makedirs(INBOX_DIR, exist_ok=True)
    rec = {"ts": now(), "target": target, "severity": severity, "msg": msg}
    with open(EVENTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(INBOX_DIR, f"{target}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log(f"  → 派单给 {target} [{severity}] {msg[:100]}")

def backend_health():
    try:
        with urllib.request.urlopen("http://localhost:8000/api/health", timeout=3) as r:
            d = json.loads(r.read().decode())
            if d.get("status") == "ok":
                return True, f"pid={d.get('pid')}"
            return False, f"status={d}"
    except Exception as e:
        return False, f"连不上: {e}"

def app_running():
    """声行.exe 是否在运行 —— 零 spawn（ctypes）"""
    procs = _ctypes_enum({'声行.exe', 'shengxing.exe'})
    return bool(procs)

def inbox_counts():
    out = {}
    if os.path.isdir(INBOX_DIR):
        for fn in os.listdir(INBOX_DIR):
            if fn.endswith(".jsonl"):
                try:
                    with open(os.path.join(INBOX_DIR, fn), encoding="utf-8") as f:
                        out[fn[:-6]] = sum(1 for _ in f)
                except Exception:
                    pass
    return out

def round_once(state):
    # ── 每轮零 spawn 止血：杀豆包拉起的 cmd/powershell/node ──
    # 守护本身 pythonw.exe，ctypes 枚举 1ms 完成，taskkill 加 CREATE_NO_WINDOW
    mcp_killed = kill_doubao_console()
    if mcp_killed:
        log(f"  [止血] 杀掉豆包拉起的 {mcp_killed} 个 console 宿主")

    rnd = state.get("round", 0) + 1
    state["round"] = rnd
    roles = state.setdefault("roles", {})
    app = app_running()
    ok, detail = backend_health()
    state["app_running"] = app
    roles["声行状态"] = {"ts": now(), "status": "OK" if app else "IDLE",
                         "detail": ("运行中" if app else "未运行（离线巡检）") + f" | 后端 {'OK' if ok else 'OFF'}"}
    if app and not ok:
        emit_event("backend", "ERROR", f"声行在运行但后端不可用: {detail}")

    # 每 5 轮：巡警（后端/同步/DB/crash）+ 弹窗盯哨（不弹黑窗口）
    if rnd == 1 or rnd % 5 == 0:
        code, out = run_py(os.path.join(SKILLS, "shengxing-watchdog", "scripts", "patrol.py"), ["--once"])
        bad = [l.strip() for l in out.splitlines() if "[WARN]" in l or "[ERROR]" in l]
        roles["巡警"] = {"ts": now(), "status": "WARN" if bad else "OK", "detail": f"{len(bad)} 条告警"}
        for l in bad[:5]:
            emit_event("后端工程师", "WARN", l)
        # 弹窗盯哨：同样每 5 轮
        code_pw, out_pw = run_py(os.path.join(SKILLS, "shengxing-watchdog", "scripts", "popup_watcher.py"), timeout=15)
        pw_lines = [l.strip() for l in out_pw.splitlines() if l.startswith("[WARN]")]
        roles["弹窗盯哨"] = {"ts": now(), "status": "WARN" if pw_lines else "OK",
                              "detail": f"异常弹窗 {len(pw_lines)} 个" if pw_lines else "无异常弹窗"}
        for l in pw_lines[:3]:
            emit_event("弹窗盯哨", "WARN", f"自发现问题（自我修复）: {l}")

    # 每 15 轮：角色守护（自动补知识库入口 + 刷新快照）
    if rnd == 2 or rnd % 15 == 0:
        code, out = run_py(os.path.join(SKILLS, "shengxing-team-manager", "scripts", "role_guardian.py"), ["--fix"])
        roles["角色守护"] = {"ts": now(), "status": "OK" if code == 0 else "WARN", "detail": "已刷新"}

    # 后端探测（每 10 轮，不调 LLM）
    if rnd == 2 or rnd % 10 == 0:
        if ok:
            code, out = run_py(BACKEND_PROBE, timeout=30)
            roles["后端探测"] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                                 "detail": (out.strip().splitlines() or [""])[-1][:80]}
        else:
            roles["后端探测"] = {"ts": now(), "status": "IDLE", "detail": "声行未运行，跳过"}

    # 前端静态探测 + QA 实时回归（每 30 轮）
    if rnd == 6 or rnd % 30 == 0:
        code, out = run_py(FRONTEND_PROBE, timeout=60)
        roles["前端探测"] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                             "detail": (out.strip().splitlines() or [""])[-1][:80]}
        if ok:
            code, out = run_py(QA_PROBE, timeout=60)
            roles["QA回归"] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                               "detail": (out.strip().splitlines() or [""])[-1][:80]}
        else:
            roles["QA回归"] = {"ts": now(), "status": "IDLE", "detail": "声行未运行，跳过"}

    # 每 360 轮（6h）：GitHub 侦察
    if rnd == 7 or rnd % 360 == 0:
        code, out = run_py(OPTIMIZER_PROBE, ["--scout"], timeout=200)
        roles["GitHub侦察"] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                               "detail": (out.strip().splitlines() or [""])[-1][:80]}

    # 每 720 轮（12h）：LLM 端到端回归（火车/机票/记忆，记忆测试自动快照恢复）
    if rnd == 8 or rnd % 720 == 0:
        if ok:
            for nm, p in [("火车E2E", TRAIN_TEST), ("机票E2E", FLIGHT_TEST), ("记忆E2E", MEMORY_TEST)]:
                code, out = run_py(p, timeout=300)
                roles[nm] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                             "detail": (out.strip().splitlines() or [""])[-1][:80]}
        else:
            roles["火车/机票/记忆E2E"] = {"ts": now(), "status": "IDLE", "detail": "声行未运行，跳过"}

    # 清理师：每 10 轮安全清理；每 30 轮整理目录 + 自动推送（声行不在运行时也照常干）
    cleaner = os.path.join(SKILLS, "shengxing-cleaner", "scripts", "cleaner.py")
    if rnd == 3 or rnd % 10 == 0:
        code, out = run_py(cleaner, ["--clean"])
        roles["清理师"] = {"ts": now(), "status": "OK" if code == 0 else "WARN", "detail": "安全清理白名单缓存"}
    if rnd == 5 or rnd % 30 == 0:
        run_py(cleaner, ["--organize", "--apply"])
        code_doc, out_doc = run_py(cleaner, ["--doc-sync"], timeout=60)
        roles["文档同步"] = {"ts": now(), "status": "OK" if code_doc == 0 else "WARN",
                             "detail": (out_doc.strip().splitlines() or [""])[-1][:80]}
        code, out = run_py(cleaner, ["--push"], timeout=120)
        roles["清理师·整理推送"] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                                    "detail": "整理目录 + 文档同步 + git push" if code == 0 else out.strip()[-80:]}
        # 版本守护：每 30 轮，对比本地 HEAD vs 远端 origin/main
        code_vs, out_vs = run_py(os.path.join(SKILLS, "shengxing-release-manager", "scripts", "version_sync.py"), timeout=20)
        # 关键字判断：明确匹配"落后"二字，避免把 API 403 警告误判成版本落后
        vs_behind = "版本落后" in out_vs
        vs_status = "WARN" if vs_behind else "OK"
        roles["版本守护"] = {"ts": now(), "status": vs_status,
                              "detail": (out_vs.strip().splitlines() or [""])[-1][:80].replace("\u2705", "(ok)").replace("\u26a0", "(warn)")}
        if vs_behind:
            emit_event("release", "WARN", f"版本落后: {(out_vs.strip().splitlines() or [''])[-1]}")

    # 每 60 轮：各专项角色全量体检
    if rnd == 4 or rnd % 60 == 0:
        for name, path in DEEP_ROLES:
            code, out = run_py(path, timeout=120)
            roles[name] = {"ts": now(), "status": "OK" if code == 0 else "WARN",
                           "detail": out.strip().splitlines()[-1][:80] if out.strip() else ""}

    state["updated"] = now()
    state["backend"] = "OK" if ok else ("ERROR" if app else "OFF")
    state["inbox"] = inbox_counts()
    state["daemon_pid"] = os.getpid()
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    with open(STATE_MD, "w", encoding="utf-8") as f:
        f.write(f"# 声行 AgentTeam 实时状态（{state['updated']}）\n\n")
        f.write(f"- 第 {rnd} 轮 | 声行: {'运行中' if app else '未运行'} | 后端: {state['backend']}\n\n| 角色 | 状态 | 详情 |\n|---|---|---|\n")
        for k, v in roles.items():
            f.write(f"| {k} | {v['status']} | {v['detail']} |\n")
        if state["inbox"]:
            f.write("\n## 待处理派单\n")
            for k, v in state["inbox"].items():
                f.write(f"- {k}: {v} 条\n")
    log(f"第 {rnd} 轮完成 | 声行 {'运行中' if app else '未运行'} | 后端 {state['backend']} | 角色 {len(roles)} 个 | 收件箱 {sum(state['inbox'].values())} 条")
    return state

def alive(pid):
    """PID 是否为活着的守护（pythonw.exe）—— 零 spawn（ctypes）
    关键：必须同时检查进程名，防止 Windows PID 重用导致误判！
    """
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

def daemon():
    import traceback
    os.makedirs(APPDATA, exist_ok=True)
    if os.path.exists(PIDFILE):
        try:
            old = int(open(PIDFILE).read().strip())
            if alive(old) and old != os.getpid():
                log(f"已有守护进程在运行 pid={old}，退出")
                return
        except Exception:
            pass
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    log(f"实时协作守护启动 pid={os.getpid()}，间隔 {ROUND_INTERVAL}s")
    state = {}
    if os.path.exists(STATE):
        try:
            state = json.load(open(STATE, encoding="utf-8"))
        except Exception:
            state = {}
    while True:
        try:
            state = round_once(state)
        except Exception as e:
            log(f"本轮异常: {e}\n{traceback.format_exc()}")
        time.sleep(ROUND_INTERVAL)

def stop():
    if not os.path.exists(PIDFILE):
        print("没有运行中的守护进程")
        return
    try:
        pid = int(open(PIDFILE).read().strip())
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        os.remove(PIDFILE)
        print(f"已停止守护进程 pid={pid}")
    except Exception as e:
        print("停止失败:", e)

def status():
    if os.path.exists(STATE_MD):
        print(open(STATE_MD, encoding="utf-8").read())
    else:
        print("暂无实时状态（守护进程可能未启动）")

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--daemon"
    if mode == "--once":
        round_once({})
    elif mode == "--status":
        status()
    elif mode == "--stop":
        stop()
    else:
        daemon()

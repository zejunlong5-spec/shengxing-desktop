#!/usr/bin/env python3
"""声行 AgentTeam 实时协作守护进程
每轮（默认 60s）由经理牵头巡检，按周期调度各角色脚本，异常自动派单到角色收件箱。
用法:
  python team_daemon.py --daemon            # 常驻后台
  python team_daemon.py --once              # 只跑一轮
  python team_daemon.py --status            # 查看实时状态
  python team_daemon.py --stop              # 停止后台进程
"""
import os, sys, time, json, subprocess, datetime, urllib.request, socket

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
FUNCTION_CHECK = os.path.join(SKILLS, "shengxing-computer-function-check", "scripts", "check_all.cjs")
FEATURE_CHECK = os.path.join(SKILLS, "shengxing-computer-function-check", "scripts", "feature_check.py")
BUILD_AND_PACK = os.path.join(AGENT_TEAM, "scripts", "build_and_pack.py")
FRONTEND_AUTO = os.path.join(AGENT_TEAM, "scripts", "frontend_auto.py")
ARCHITECT_AUTO = os.path.join(AGENT_TEAM, "scripts", "architect_auto.py")
FUNC_CHECK_AUTO = os.path.join(AGENT_TEAM, "scripts", "func_check_auto.py")

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{now()}] {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    # pythonw.exe 无控制台，print 会触发 GBK/emoji 编码异常导致 daemon crash
    # 只有 debug 模式（--once 跑在 python.exe 上）才需要 print
    if PY.endswith("python.exe") or "--once" in sys.argv or "--status" in sys.argv:
        try:
            print(line)
        except Exception:
            pass

def _find_node():
    """硬编码 node.exe 定位：优先 Trae 自带的，fallback PATH 找"""
    # Trae 自带 node（最可靠，PATH 经常没它）
    for p in [
        r"C:\Users\Loen\.trae-cn\binaries\node\versions\26.14.0\node.exe",
        r"C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe",
    ]:
        if os.path.exists(p):
            return p
        import glob as _g
        hits = _g.glob(p)
        if hits:
            return sorted(hits)[-1]
    # fallback PATH
    try:
        r = subprocess.run(["where.exe", "node"], capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return "node"  # 最后兜底

NODE = _find_node()

def run_py(path, args=(), timeout=90, **kwargs):
    """静默运行角色脚本，不弹终端窗口。子进程强制 pythonw + CREATE_NO_WINDOW。
    **kwargs 吞掉 label/dir 等多余关键字参数（历史调用兼容性）。"""
    if not os.path.exists(path):
        return 1, f"脚本不存在: {path}"
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        cwd = kwargs.get('dir') or kwargs.get('cwd') or None
        creationflags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        # 关键：PY 已经是 pythonw.exe（_silent_python 做的），再加 CREATE_NO_WINDOW 双保险
        r = subprocess.run([PY, path] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env,
                           creationflags=creationflags, cwd=cwd)
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out
    except Exception as e:
        return 1, str(e)

def run_node(path, args=(), timeout=90):
    """静默运行 node 脚本，不弹终端窗口。硬编码 Trae node.exe + CREATE_NO_WINDOW + STARTUPINFO 三重保险。"""
    if not os.path.exists(path):
        return 1, f"脚本不存在: {path}"
    creationflags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
    startupinfo = subprocess.STARTUPINFO(dwFlags=0x00000001, wShowWindow=0) if sys.platform == "win32" else None
    # 注意：windowsHide 是 Popen 参数，subprocess.run 不支持！
    try:
        r = subprocess.run([NODE, path] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=creationflags,
                           startupinfo=startupinfo)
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

def app_running():
    """声行.exe 是否在运行。
    优先用 backend 8000 端口探测（最可靠，绕开 tasklist 中文编码问题），
    再 fallback 到 tasklist + Get-Process 双重检查。"""
    # 方法 1: backend 端口（最可靠）
    try:
        s = socket.socket(); s.settimeout(1.5)
        s.connect(('127.0.0.1', 8000))
        s.close()
        # 端口通了但可能不是声行的 backend — 再确认一下路径
        try:
            import urllib.request
            r = urllib.request.urlopen('http://127.0.0.1:8000/api/sign/status', timeout=2)
            if r.status == 200:
                return True  # backend OK = 声行在运行
        except Exception:
            pass
    except Exception:
        pass

    # 方法 2: PowerShell Get-Process（避开 tasklist GBK/UTF-8 混合编码）
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process | Where-Object { $_.ProcessName -like '*声行*' -or $_.ProcessName -like '*ShengXing*' } | Select-Object -First 1 -ExpandProperty ProcessName"],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10).stdout
        if out.strip():
            return True
    except Exception:
        pass

    return False

def round_once(state):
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

    # ── 版本自动更新（每 5 轮 = 5 分钟检查一次）────────────────
    # build_and_pack.py 内部判断 git HEAD time vs asar mtime
    # 差 > 60s 才打，否则跳过（零开销）
    # 打了只覆盖 asar，不 kill 声行 — 用户下次启动就是新版
    if rnd % 5 == 0:
        code_bp, out_bp = run_py(BUILD_AND_PACK, timeout=180, label='版本自动更新')
        roles["版本更新"] = {"ts": now(), "status": "OK" if code_bp == 0 else "WARN",
                             "detail": (out_bp.strip().splitlines() or [""])[-1][:100]
                                       if out_bp.strip() else ("OK" if code_bp == 0 else "FAIL")}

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

        # 功能验证师：电脑控制 13 项 + 后端全功能（工具注册/日程/火车票/机票/语音/基础服务）
        # + feature_check.py（导航/天气/记忆 直接函数验证）
        # 默认 --dry-run：跳过 open_app 避免弹一堆窗口
        # 只有手动跑 pythonw team_daemon.py --force 时才真开应用
        force_flag = "--force" in sys.argv
        code_n, out_n = run_node(FUNCTION_CHECK,
                                 ["--force"] if force_flag else ["--dry-run"],
                                 timeout=120)
        cc_last = (out_n.strip().splitlines() or [""])[-1][:60] if out_n.strip() else ("OK" if code_n == 0 else "FAIL")
        if ok:
            code_fc, out_fc = run_py(FEATURE_CHECK, timeout=90)
            fc_last = (out_fc.strip().splitlines() or [""])[-1][:60] if out_fc.strip() else ("OK" if code_fc == 0 else "FAIL")
        else:
            code_fc, fc_last = 1, "声行未运行，跳过"
        roles["功能验证师"] = {"ts": now(), "status": "OK" if (code_n == 0 and code_fc == 0) else "WARN",
                               "detail": f"电脑控制 {cc_last} | 导航/天气/记忆 {fc_last}"}

        # === 三个"手动派单"角色的自动处理脚本 ===
        # 读 .jsonl 收件箱 → 尝试自动修复 → 清已处理派单
        code_f, out_f = run_py(FRONTEND_AUTO, ["--once"], timeout=30)
        roles["frontend_auto"] = {"ts": now(), "status": "OK" if code_f == 0 else "WARN",
                                   "detail": (out_f.strip().splitlines() or [""])[-1][:80]}
        code_a, out_a = run_py(ARCHITECT_AUTO, ["--once"], timeout=30)
        roles["architect_auto"] = {"ts": now(), "status": "OK" if code_a == 0 else "WARN",
                                    "detail": (out_a.strip().splitlines() or [""])[-1][:80]}
        code_c, out_c = run_py(FUNC_CHECK_AUTO, ["--once"], timeout=120)
        roles["func_check_auto"] = {"ts": now(), "status": "OK" if code_c == 0 else "WARN",
                                     "detail": (out_c.strip().splitlines() or [""])[-1][:80]}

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
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, timeout=8).stdout
        return str(pid) in out
    except Exception:
        return False

def daemon():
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
            log(f"本轮异常: {e}")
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
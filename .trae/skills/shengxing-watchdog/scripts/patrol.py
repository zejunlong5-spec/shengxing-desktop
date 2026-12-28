#!/usr/bin/env python3
"""
声行后台巡警 — 只读巡检，不杀进程不重启
每 5 分钟一轮，异常写 patrol_report.log
"""
import os, sys, time, sqlite3, hashlib, glob, datetime

BASE = "http://localhost:8000"
DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
LOG = os.path.expandvars(r"%APPDATA%\声行\patrol_report.log")
CRASH_LOG = os.path.expandvars(r"%APPDATA%\声行\crash.log")

DEV_ROOT = r"D:\timeplay\TimePlay\calendar_backend"
# 2026-12-29：原来指向 12-28 之前的旧安装版 D:\timeplay\ShengXing，导致"7 个不同步"天天报假警。
# 现在对准当前出包（win-unpacked），语义变成"源码 vs 最新包"，报出来才是真的忘了重打包。
PROD_ROOT = r"D:\timeplay\TimePlay\frontend\dist-electron\win-unpacked\resources\calendar_backend"

CHECK_INTERVAL = 300  # 5 分钟
DEV_VENV = os.path.join(DEV_ROOT, ".venv", "Scripts", "python.exe")

def log(msg, level="INFO"):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)

def md5(p):
    try:
        h = hashlib.md5()
        with open(p, "rb") as f:
            for c in iter(lambda: f.read(8192), b""): h.update(c)
        return h.hexdigest()
    except: return None

def check_backend():
    try:
        import requests
        r = requests.get(f"{BASE}/api/health", timeout=3)
        d = r.json()
        if d.get("status") == "ok":
            return "OK", f"pid={d.get('pid')}"
        return "WARN", f"status={d}"
    except Exception as e:
        return "ERROR", f"连不上: {e}"

def check_python_sync():
    mismatched = []
    for sub in ["agent", "routes", ""]:
        dev_dir = os.path.join(DEV_ROOT, sub)
        prod_dir = os.path.join(PROD_ROOT, sub)
        if not os.path.isdir(dev_dir): continue
        if not os.path.isdir(prod_dir):
            mismatched.append(f"{sub or '(root)'}: 生产目录不存在"); continue
        for df in glob.glob(os.path.join(dev_dir, "*.py")):
            fn = os.path.basename(df)
            pf = os.path.join(prod_dir, fn)
            dm, pm = md5(df), md5(pf)
            if not pm: mismatched.append(f"{sub}/{fn}: 生产不存在")
            elif dm != pm: mismatched.append(f"{sub}/{fn}: 不一致")
    if mismatched:
        return "WARN", f"{len(mismatched)} 个不同步: {mismatched[:3]}"
    return "OK", "全部一致"

def check_db():
    if not os.path.exists(DB):
        return "ERROR", "DB 文件不存在"
    try:
        conn = sqlite3.connect(DB, timeout=3)
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        conn.close()
        if result != "ok":
            return "ERROR", f"integrity_check={result}"
        return "OK", "完整性 ok"
    except Exception as e:
        return "ERROR", f"DB 连接失败: {e}"

def check_crash_new():
    """最近 10 分钟 crash.log 里有新错误吗"""
    if not os.path.exists(CRASH_LOG):
        return "OK", "crash.log 不存在（正常）"
    try:
        mtime = os.path.getmtime(CRASH_LOG)
        age_min = (time.time() - mtime) / 60
        if age_min > 15:
            return "OK", f"crash.log 最近 {age_min:.0f} 分钟没更新"
        # 读最新 30 行看有无关键词
        with open(CRASH_LOG, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-30:]
        # 2026-12-29：GPU 进程 crashed 是 Electron 在虚拟显卡/远程桌面/驱动不兼容时的常见降级，
        # 会自动 fallback 软件渲染、界面照常可用，不是功能缺陷。剔除这行，避免每 5 轮假警报。
        tail = "".join(l for l in lines if '"serviceName":"GPU"' not in l).lower()
        bad_kw = ["error", "exception", "crashed", "import", "lock", "singleton"]
        hits = [k for k in bad_kw if k in tail]
        if hits:
            return "WARN", f"crash.log 有新关键词: {hits}"
        return "OK", f"crash.log 最近更新但无错误关键词"
    except Exception as e:
        return "WARN", f"读 crash.log 失败: {e}"

def patrol():
    log("══════ 开始巡检 ══════")
    checks = [
        ("后端健康", check_backend),
        ("Python 同步", check_python_sync),
        ("DB 完整性", check_db),
        ("crash 新错误", check_crash_new),
    ]
    ok_count = 0
    for name, fn in checks:
        status, detail = fn()
        if status == "OK": ok_count += 1
        log(f"  [{status}] {name}: {detail}")
    log(f"══════ 本轮: {ok_count}/{len(checks)} OK ══════")

def main():
    log("后台巡警启动", "INFO")
    while True:
        try:
            patrol()
        except Exception as e:
            log(f"巡检异常: {e}", "ERROR")
        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    if "--once" in sys.argv:
        patrol()
    else:
        main()

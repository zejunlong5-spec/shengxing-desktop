#!/usr/bin/env python3
"""
声行后台巡警 — 只读巡检，不杀进程不重启
每 5 分钟一轮，异常写 patrol_report.log
"""
import os, sys, time, sqlite3, hashlib, glob, datetime, re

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
    """最近 15 分钟 crash.log 里有新错误吗（跳过 watchdog 心跳与 GPU 降级行）"""
    if not os.path.exists(CRASH_LOG):
        return "OK", "crash.log 不存在（正常）"
    try:
        mtime = os.path.getmtime(CRASH_LOG)
        age_min = (time.time() - mtime) / 60
        if age_min > 15:
            return "OK", f"crash.log 最近 {age_min:.0f} 分钟没更新"
        # 2026-12-29：watchdog 每 10 秒往 crash.log 写一行「心跳#N parentAlive=…」，
        # 原实现只读最后 30 行 → 窗口里永远只有心跳，真正的崩溃/异常被挤出去，
        # 巡警长期假 OK（实测 16483 行里近 800 行有 427 行是桌宠拖动诊断）。
        # 改为读最后 800 行、跳过心跳与 GPU 降级行，只统计 15 分钟内的真实记录。
        with open(CRASH_LOG, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-800:]
        cutoff = time.time() - 15 * 60
        recent = []
        for line in lines:
            if "[watchdog] 心跳" in line or '"serviceName":"GPU"' in line:
                continue
            head = line[1:].split("]", 1)[0] if line.startswith("[") else ""
            try:
                ts = datetime.datetime.strptime(head[:19], "%Y-%m-%dT%H:%M:%S").replace(
                    tzinfo=datetime.timezone.utc).timestamp()
            except Exception:
                continue  # 没时间戳的行不参与，避免历史行每轮重复报警
            if ts >= cutoff:
                recent.append(line)
        if not recent:
            return "OK", "crash.log 近 15 分钟只有心跳，无新记录"
        bad_kw = ["error", "exception", "crashed", "import", "lock", "singleton"]
        # 2026-12-29：原实现把窗口内所有行拼成一段再做子串匹配，正常启动行
        # 「pet init pos=(…) size locked 240x320」里的 locked 会命中 lock，
        # 于是每次开机都误报一次 WARN 并给后端工程师派单（22:35 那轮实测）。
        # 改为：① 先剔除已知正常行；② 逐行匹配；③ lock 收紧，clock/block 不算。
        benign = re.compile(
            r"size locked"
            r"|error(code)?\s*[=:]\s*(null|none|0|false)\b"
            r"|\berrors?\s*=\s*0\b"
            r"|\bno (new )?errors?\b",
            re.I,
        )
        kw_re = {k: re.compile(re.escape(k), re.I) for k in bad_kw}
        kw_re["lock"] = re.compile(r"(?<![cb])lock", re.I)
        hits = []
        for line in recent:
            if benign.search(line):
                continue
            for k, rx in kw_re.items():
                if rx.search(line) and k not in hits:
                    hits.append(k)
        if hits:
            return "WARN", f"crash.log 近 15 分钟有错误关键词: {hits}（{len(recent)} 行）"
        return "OK", f"crash.log 近 15 分钟 {len(recent)} 行，无错误关键词"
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

#!/usr/bin/env python3
"""声行发布与版本检查（只读 + 可选备份）"""
import os, sys, json, shutil, datetime, urllib.request

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
DB = os.path.join(APPDATA, "calendar.db")
BACKUP_DIR = os.path.join(APPDATA, "backups")
PKG = r"D:\timeplay\TimePlay\frontend\package.json"
TRAE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
QUEUE = os.path.join(TRAE, "agent-team", "patch_queue", "pending.json")
OUT = os.path.join(APPDATA, "release_report.md")

def health():
    try:
        with urllib.request.urlopen("http://localhost:8000/api/health", timeout=3) as r:
            d = json.loads(r.read().decode())
            return d.get("status") == "ok", d.get("pid")
    except Exception as e:
        return False, str(e)

def version():
    try:
        return json.load(open(PKG, "r", encoding="utf-8")).get("version", "unknown")
    except Exception:
        return "unknown"

def queue():
    if not os.path.exists(QUEUE):
        return []
    try:
        return json.load(open(QUEUE, "r", encoding="utf-8"))
    except Exception:
        return []

def backup():
    if not os.path.exists(DB):
        print("DB 不存在，无法备份")
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dst = os.path.join(BACKUP_DIR, f"calendar_{datetime.datetime.now():%Y%m%d_%H%M%S}.db")
    shutil.copy2(DB, dst)
    print(f"已备份 DB -> {dst}")

def main():
    print("=" * 50)
    print("声行发布就绪检查")
    print("=" * 50)
    ok, pid = health()
    print(f"后端: {'OK pid=' + str(pid) if ok else '不可用 ' + str(pid)}")
    print(f"前端版本: {version()}")
    q = queue()
    print(f"Patch 队列: {len(q)} 项待应用")
    for e in q[:5]:
        print(f"  - [{e.get('status')}] {e.get('desc')}")

    if "--backup" in sys.argv:
        backup()

    os.makedirs(APPDATA, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 发布报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 后端: {'OK' if ok else '不可用'}\n- 版本: {version()}\n- Patch 队列: {len(q)} 项\n")

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
安全 Patch 队列 — 改进先测好排队，下次重启生效
不影响正常运行，只做：记录 + 验证 + 排队

用法:
  python3 patch_queue.py add   "修复 TTS 延迟" memory.py agent.py   # 等重启
  python3 patch_queue.py list                                    # 查看队列
  python3 patch_queue.py verify                                  # 冒烟验证队列内容
"""
import os, sys, json, datetime, hashlib, time

QUEUE_DIR = os.path.join(os.path.dirname(__file__), "..", "patch_queue")
QUEUE_FILE = os.path.join(QUEUE_DIR, "pending.json")
APPDATA_DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")

def load_queue():
    os.makedirs(QUEUE_DIR, exist_ok=True)
    if not os.path.exists(QUEUE_FILE): return []
    try: return json.load(open(QUEUE_FILE, "r", encoding="utf-8"))
    except: return []

def save_queue(q):
    os.makedirs(QUEUE_DIR, exist_ok=True)
    json.dump(q, open(QUEUE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def add(desc, files):
    q = load_queue()
    entry = {
        "id": f"patch_{int(time.time())}",
        "desc": desc,
        "files": files,
        "created": datetime.datetime.now().isoformat(),
        "status": "pending",
        "verified": False,
    }
    q.append(entry)
    save_queue(q)
    print(f"✅ Patch 已入队: {entry['id']}")
    print(f"   描述: {desc}")
    print(f"   涉及: {', '.join(files)}")
    print(f"   状态: 等下次重启生效（不影响当前运行）")

def list_queue():
    q = load_queue()
    if not q:
        print("📭 Patch 队列为空")
        return
    print(f"📋 Patch 队列（{len(q)} 项）")
    for e in q:
        status_icon = "✅" if e["verified"] else "⏳"
        print(f"  {status_icon} [{e['id']}] {e['desc']}")
        print(f"      文件: {', '.join(e['files'])}")
        print(f"      状态: {e['status']} | 创建: {e['created'][:19]}")

def verify():
    """对队列里的 patch 做冒烟验证"""
    q = load_queue()
    if not q:
        print("📭 队列为空，无需要验证")
        return
    print("═══ 冒烟验证 patch_queue ═══")
    # 调 rebuild-smoke-test
    import subprocess
    smoke = os.path.expandvars(r"%APPDATA%\Trae-CN\default\.trae\skills\shengxing-rebuild-smoke-test\scripts\smoke_test.py")
    try:
        r = subprocess.run([sys.executable, smoke], capture_output=True, text=True, timeout=300)
        ok = "全部通过" in r.stdout
        print(f"冒烟结果: {'✅ 通过' if ok else '❌ 失败'}")
        if not ok: print(r.stdout[-200:])
        for e in q:
            e["verified"] = ok
            e["verify_result"] = "pass" if ok else "fail"
            e["verified_at"] = datetime.datetime.now().isoformat()
        save_queue(q)
    except Exception as ex:
        print(f"验证异常: {ex}")

def main():
    import time
    if len(sys.argv) < 2:
        print("用法: patch_queue.py add|list|verify")
        return
    cmd = sys.argv[1]
    if cmd == "add":
        if len(sys.argv) < 3: print("需要描述"); return
        desc = sys.argv[2]
        files = sys.argv[3:] or []
        add(desc, files)
    elif cmd == "list": list_queue()
    elif cmd == "verify": verify()
    else: print(f"未知命令: {cmd}")

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""优化师实时巡检：Patch 队列 / Git remote / 训练资产；--scout 额外跑 GitHub 侦察"""
import os, sys, json, glob, subprocess

AGENT_TEAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = r"D:\timeplay\TimePlay"
PENDING = os.path.join(AGENT_TEAM, "patch_queue", "pending.json")
SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "github_scout.py")
PASS = FAIL = 0

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1; print(f"  OK  {name}")
    else:
        FAIL += 1; print(f"  FAIL {name} {detail}")

print("=== 优化师实时巡检 ===")
try:
    pending = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else []
    check("patch_queue 可读", isinstance(pending, list), str(pending)[:60])
    print(f"  待应用 Patch: {len(pending)} 项")
except Exception as e:
    check("patch_queue 可读", False, str(e))

try:
    r = subprocess.run(["git", "-C", REPO, "remote", "-v"], capture_output=True, text=True, timeout=15)
    check("Git origin 已配置", "origin" in (r.stdout or ""))
    print("  Gitee:", "已配置" if "gitee" in (r.stdout or "").lower() else "未配置（跳过推送）")
except Exception as e:
    check("Git origin 已配置", False, str(e))

saves = glob.glob(os.path.join(REPO, "calendar_backend", "training", "saves", "*"))
check("训练资产目录可读", os.path.isdir(os.path.join(REPO, "calendar_backend", "training")),
      f"saves={len(saves)}")
print(f"  training/saves: {len(saves)} 项")

if "--scout" in sys.argv and os.path.exists(SCOUT):
    print("  运行 GitHub 侦察...")
    r = subprocess.run([sys.executable, SCOUT], capture_output=True, text=True, timeout=180)
    check("GitHub 侦察执行", r.returncode == 0, (r.stderr or "")[:80])

print(f"优化师巡检: {PASS}/{PASS+FAIL} 通过")
sys.exit(0 if FAIL == 0 else 1)

#!/usr/bin/env python3
"""优化师实时巡检：Patch 队列 / Git remote / 训练资产 / 依赖体检；--scout 额外跑 GitHub 侦察

2026-12-29 改（原来这里是假通过）：
  旧版 --scout 只看 github_scout.py 的退出码，而它在 API 403 限流、没装 requests、
  一个项目都没搜到时照样 exit 0 → 看板显示「优化师巡检 4/4 通过」，其实什么都没搜到。
  现在：
    - 依赖体检（dep_audit.py）是真活：查后端 import 的模块在打包/部署运行时里到底有没有，
      顺手抓「已声明却没装进包」和源码语法告警；
    - GitHub 侦察如实区分「搜到了」和「没搜到（限流/没 token）」，没搜到算跳过，不算通过。
"""
import glob
import json
import os
import subprocess
import sys

AGENT_TEAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
REPO = r"D:\timeplay\TimePlay"
PENDING = os.path.join(AGENT_TEAM, "patch_queue", "pending.json")
SCOUT = os.path.join(SCRIPTS, "github_scout.py")
DEP_AUDIT = os.path.join(SCRIPTS, "dep_audit.py")
SCOUT_REPORT = os.path.expandvars(r"%APPDATA%\声行\github_recommendations.json")
CREATE_NO_WINDOW = 0x08000000

PASS = FAIL = 0
SKIPPED = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  OK  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


print("=== 优化师实时巡检 ===")

try:
    pending = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else []
    check("patch_queue 可读", isinstance(pending, list), str(pending)[:60])
    print(f"  待应用 Patch: {len(pending)} 项")
except Exception as e:
    check("patch_queue 可读", False, str(e))

try:
    r = subprocess.run(["git", "-C", REPO, "remote", "-v"], capture_output=True, text=True,
                       timeout=15, creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    check("Git origin 已配置", "origin" in (r.stdout or ""))
    print("  Gitee:", "已配置" if "gitee" in (r.stdout or "").lower() else "未配置（跳过推送）")
except Exception as e:
    check("Git origin 已配置", False, str(e))

saves = glob.glob(os.path.join(REPO, "calendar_backend", "training", "saves", "*"))
check("训练资产目录可读", os.path.isdir(os.path.join(REPO, "calendar_backend", "training")),
      f"saves={len(saves)}")
print(f"  training/saves: {len(saves)} 项")

# ── 依赖体检（真活：离线、确定性、每轮都跑）──────────────────────────────
if os.path.exists(DEP_AUDIT):
    try:
        r = subprocess.run([sys.executable, DEP_AUDIT, "--json"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=240,
                           creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        out = (r.stdout or "") + (r.stderr or "")
        last = (out.strip().splitlines() or [""])[-1][:100]
        check("依赖体检（打包/部署运行时）", r.returncode == 0, last)
        for line in out.splitlines():
            if line.strip().startswith(("FAIL", "WARN")):
                print("    " + line.strip()[:160])
    except Exception as e:
        check("依赖体检（打包/部署运行时）", False, f"{type(e).__name__}: {e}")
else:
    SKIPPED.append("依赖体检（脚本不存在）")

# ── GitHub 侦察（如实：没搜到就是跳过，不是通过）────────────────────────
if "--scout" in sys.argv and os.path.exists(SCOUT):
    print("  运行 GitHub 侦察...")
    try:
        r = subprocess.run([sys.executable, SCOUT], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=200,
                           creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        total = 0
        errors = []
        try:
            rep = json.load(open(SCOUT_REPORT, encoding="utf-8"))
            meta = rep.get("_meta") or {}
            total = int(meta.get("total_projects") or 0)
            errors = meta.get("errors") or []
        except Exception:
            pass
        if total > 0:
            check(f"GitHub 侦察有结果（{total} 个候选）", r.returncode == 0, (r.stderr or "")[:80])
        else:
            reason = (errors[0] if errors else "搜索返回空")[:80]
            SKIPPED.append(f"GitHub 侦察无结果（{reason}）")
            print(f"  SKIP GitHub 侦察无结果：{reason}")
    except Exception as e:
        SKIPPED.append(f"GitHub 侦察没跑成（{type(e).__name__}: {e}）")
        print(f"  SKIP GitHub 侦察没跑成：{e}")

tail = f"优化师巡检: {PASS}/{PASS + FAIL} 通过"
if SKIPPED:
    tail += f" | 跳过 {len(SKIPPED)} 项：{'；'.join(SKIPPED)[:120]}"
print(tail)
sys.exit(0 if FAIL == 0 else 1)

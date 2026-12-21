#!/usr/bin/env python3
"""computer-function-check 角色自动处理脚本

读 computer-function-check.jsonl 收件箱，跑 check_all.cjs 验证修复：
  - 调 check_all.cjs → 看是否还能过 → 不过就告警

用法: python func_check_auto.py --once
"""
import os, sys, json, subprocess, datetime, glob

HERE = os.path.dirname(os.path.abspath(__file__))
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
INBOX = os.path.join(APPDATA, "role_inbox", "computer-function-check.jsonl")
LOG = os.path.join(APPDATA, "func_check_auto.log")
SKILLS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "skills")
CHECK_CJS = os.path.join(SKILLS, "shengxing-computer-function-check", "scripts", "check_all.cjs")
FEATURE_PY = os.path.join(SKILLS, "shengxing-computer-function-check", "scripts", "feature_check.py")

CREATE_NO_WINDOW = 0x08000000

def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception: pass
    if "--once" in sys.argv:
        try: print(f"[{ts}] {msg}")
        except: pass

def read_inbox():
    if not os.path.exists(INBOX): return []
    try:
        return [json.loads(l) for l in open(INBOX, encoding="utf8").read().strip().splitlines() if l.strip()]
    except: return []

def clear_inbox():
    if os.path.exists(INBOX):
        os.remove(INBOX)
        os.makedirs(os.path.dirname(INBOX), exist_ok=True)

def find_node():
    for p in [
        r"C:\Users\Loen\.trae-cn\binaries\node\versions\26.14.0\node.exe",
        r"C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe",
    ]:
        if os.path.exists(p): return p
        hits = glob.glob(p)
        if hits: return sorted(hits)[-1]
    return "node"

def run_check():
    """跑 check_all.cjs --dry-run（跳过 open_app，不弹窗）
    只有手动传 --force 才真开应用
    """
    if not os.path.exists(CHECK_CJS):
        return 1, f"check_all.cjs 不存在: {CHECK_CJS}"
    node = find_node()
    force = "--force" in sys.argv
    try:
        args = [node, CHECK_CJS] + (["--force"] if force else ["--dry-run"])
        r = subprocess.run(args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120,
                          creationflags=CREATE_NO_WINDOW)
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 1, "check_all.cjs 超时 120s"
    except Exception as e:
        return 1, str(e)

def run():
    items = read_inbox()
    if not items:
        log("computer-function-check 收件箱空，跳过")
        return 0
    log(f"computer-function-check 收件箱 {len(items)} 条，开始处理")

    for r in items:
        msg = r.get("msg", "")
        log(f"  [{r.get('severity','?')}] {msg[:80]}")

    # 跑 check_all.cjs 验证修复
    log(f"  → 跑 check_all.cjs 验证修复...")
    rc, out = run_check()

    # 摘要
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    summary = lines[-3:] if len(lines) >= 3 else lines
    for l in summary:
        log(f"    {l[:120]}")

    if rc == 0:
        log(f"  ✅ check_all.cjs 通过 (rc=0)")
    else:
        log(f"  ⚠️  check_all.cjs 未通过 (rc={rc}) — 修复可能不完整")

    # 再跑导航/天气/记忆 直接函数巡检
    if os.path.exists(FEATURE_PY):
        log(f"  → 跑 feature_check.py 验证导航/天气/记忆...")
        try:
            r2 = subprocess.run([sys.executable, FEATURE_PY], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=90,
                                creationflags=CREATE_NO_WINDOW)
            out2 = (r2.stdout or "") + (r2.stderr or "")
            for l in [x.strip() for x in out2.splitlines() if x.strip()][-2:]:
                log(f"    {l[:120]}")
            log(f"  {'✅' if r2.returncode == 0 else '⚠️'} feature_check.py rc={r2.returncode}")
        except Exception as e:
            log(f"  ⚠️ feature_check.py 运行失败: {e}")

    clear_inbox()
    log(f"处理完成，收件箱已清")
    return 0

if __name__ == "__main__":
    sys.exit(run())

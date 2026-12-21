#!/usr/bin/env python3
"""前端角色实时探测（静态检查，不触发构建）"""
import os, sys, glob, shutil, subprocess

FE = r"D:\timeplay\TimePlay\frontend"
APP = r"D:\timeplay\ShengXing\resources"
PASS = FAIL = 0

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1; print(f"  OK  {name}")
    else:
        FAIL += 1; print(f"  FAIL {name} {detail}")

print("=== 前端实时探测 ===")
dist = os.path.join(FE, "dist")
check("dist/index.html 存在", os.path.exists(os.path.join(dist, "index.html")))
assets = glob.glob(os.path.join(dist, "assets", "pet-*.js"))
check("pet bundle 存在", len(assets) > 0)
check("main bundle 存在", len(glob.glob(os.path.join(dist, "assets", "main-*.js"))) > 0)
check("app.asar 存在", os.path.exists(os.path.join(APP, "app.asar")))

node = shutil.which("node")
for f in ["main.cjs", "preload.cjs"]:
    p = os.path.join(FE, "electron", f)
    ok = os.path.exists(p)
    if ok and node:
        try:
            r = subprocess.run([node, "--check", p], capture_output=True, timeout=15)
            ok = r.returncode == 0
        except Exception:
            ok = False
    check(f"electron/{f} 语法正常", ok)

print(f"前端探测: {PASS}/{PASS+FAIL} 通过")
sys.exit(0 if FAIL == 0 else 1)

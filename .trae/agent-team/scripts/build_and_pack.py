#!/usr/bin/env python3
"""
声行前端 build → asar 打包 → 覆盖安装目录 → 可选重启声行

一键脚本。开发改完代码后跑这个，确保用户桌面上的声行是最新版。

用法:
    python build_and_pack.py --dev-root D:\\timeplay\\TimePlay
    python build_and_pack.py --install-root D:\\timeplay\\ShengXing --restart
    python build_and_pack.py --dry-run     # 只检查版本差，不打

daemon 自动调用: 每 30 轮检查 git commit time vs asar mtime，落后时自动跑
"""
import os, sys, subprocess, time, glob, shutil, argparse

# ── 默认路径 ────────────────────────────────────────────────────
DEV_ROOT = r"D:\timeplay\TimePlay"
INSTALL_ROOT = r"D:\timeplay\ShengXing"
ASAR_PATH = os.path.join(INSTALL_ROOT, "resources", "app.asar")
FRONTEND_DIR = os.path.join(DEV_ROOT, "frontend")

# Trae 自带 node/npm
NODE_DIR = None
for p in glob.glob(r"C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe"):
    NODE_DIR = os.path.dirname(p)
    break

def log(msg): print(f"[{time.strftime('%H:%M:%S')}] {msg}")

def run(cmd, cwd=None, timeout=180, env=None):
    """跑命令，返回 (rc, stdout, stderr)"""
    merged_env = os.environ.copy()
    if env: merged_env.update(env)
    # 加 node 到 PATH
    if NODE_DIR and NODE_DIR not in merged_env.get("PATH", ""):
        merged_env["PATH"] = NODE_DIR + os.pathsep + merged_env.get("PATH", "")
    
    # Windows 下 .cmd 文件必须用 shell=True
    first = cmd[0] if cmd else ""
    use_shell = first.lower().endswith(".cmd")
    
    try:
        # Windows 下 .cmd 必须 shell=True；npm 也在 Windows 上常是 .cmd
        use_shell = (first.lower().endswith(".cmd") or 
                     (os.name == "nt" and first.lower() in ("npm", "npx", "node", "git")))
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=merged_env, encoding="utf-8", errors="replace",
                           shell=use_shell)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except FileNotFoundError as e:
        return -1, "", str(e)

def get_git_head_time():
    """开发仓库 HEAD commit 时间戳（秒）"""
    try:
        rc, out, _ = run(["git", "log", "--format=%ct", "-1"], cwd=DEV_ROOT)
        return int(out) if rc == 0 and out.isdigit() else 0
    except: return 0

def get_asar_mtime():
    if os.path.exists(ASAR_PATH):
        return os.stat(ASAR_PATH).st_mtime
    return 0

def needs_update():
    """asar 落后 git HEAD 超过 60s → 需要更新"""
    git_t = get_git_head_time()
    asar_t = get_asar_mtime()
    if not git_t or not asar_t:
        return True  # 拿不到时间戳 → 保守更新
    diff = git_t - asar_t
    if diff > 60:
        log(f"⚠️ asar 落后 git HEAD {diff:.0f}s  → 需要更新")
        return True
    log(f"✅ asar 是最新的（领先 {-diff:.0f}s）")
    return False

def step1_vite_build():
    """vite build 前端"""
    log("Step 1: vite build")
    if not os.path.exists(os.path.join(FRONTEND_DIR, "package.json")):
        log(f"❌ {FRONTEND_DIR} 不存在")
        return False
    
    rc, out, err = run(["npm", "run", "build"], cwd=FRONTEND_DIR, timeout=180)
    if rc != 0:
        log(f"❌ vite build 失败 rc={rc}")
        log(err[-500:])
        return False
    # 找产物
    dist = os.path.join(FRONTEND_DIR, "dist")
    if not os.path.exists(dist):
        log("❌ dist/ 没生成")
        return False
    js_count = len([f for f in os.listdir(os.path.join(dist, "assets")) if f.endswith(".js")])
    log(f"✅ vite build 完成: {js_count} 个 .js 产物")
    return True

def step2_pack_asar():
    """把 dist + electron + package.json 打成 asar"""
    log("Step 2: 打 asar")
    
    # 临时构建目录
    build_dir = os.path.join(FRONTEND_DIR, "_asar_build")
    if os.path.exists(build_dir):
        shutil.rmtree(build_dir)
    os.makedirs(build_dir)
    
    # 复制产物
    for src, dst in [("dist", "dist"), ("electron", "electron"), ("package.json", "package.json")]:
        s = os.path.join(FRONTEND_DIR, src)
        d = os.path.join(build_dir, dst)
        if os.path.exists(s):
            if os.path.isdir(s):
                shutil.copytree(s, d, ignore=shutil.ignore_patterns("*.test.cjs", "__pycache__"))
            else:
                shutil.copy2(s, d)
    
    # 安装 asar（devDependency）
    rc, _, _ = run(["npm", "install", "@electron/asar", "--save-dev"],
                   cwd=FRONTEND_DIR, timeout=60)
    asar_bin = os.path.join(FRONTEND_DIR, "node_modules", ".bin", "asar.cmd")
    if not os.path.exists(asar_bin):
        # 试试全局
        rc, out, _ = run(["npx", "@electron/asar", "--version"], cwd=FRONTEND_DIR, timeout=30)
        if rc != 0:
            log("❌ asar 不可用")
            shutil.rmtree(build_dir, ignore_errors=True)
            return False
        asar_bin = None  # npx 模式
    
    # 打 asar
    # 先 backup 旧的
    if os.path.exists(ASAR_PATH):
        bak = ASAR_PATH + ".bak"
        shutil.copy2(ASAR_PATH, bak)
    
    # 确保安装目录存在
    os.makedirs(os.path.dirname(ASAR_PATH), exist_ok=True)
    
    if asar_bin:
        rc, out, err = run([asar_bin, "pack", build_dir, ASAR_PATH], cwd=FRONTEND_DIR, timeout=60)
    else:
        rc, out, err = run(["npx", "@electron/asar", "pack", build_dir, ASAR_PATH],
                          cwd=FRONTEND_DIR, timeout=60)
    
    # 清理
    shutil.rmtree(build_dir, ignore_errors=True)
    
    if rc != 0:
        log(f"❌ asar 打包失败 rc={rc}")
        log(err[-500:])
        return False
    
    size = os.path.getsize(ASAR_PATH)
    mtime = time.strftime("%H:%M:%S", time.localtime(os.stat(ASAR_PATH).st_mtime))
    log(f"✅ asar 覆盖成功: {mtime}  {size:,}B")
    return True

def step3_verify_asar(extra_patterns=None):
    """验证 asar 里包含关键修复"""
    log("Step 3: 验证 asar 内容")
    if not os.path.exists(ASAR_PATH):
        log("❌ asar 不存在")
        return False
    
    data = open(ASAR_PATH, "rb").read()
    required = [b"executeAction", b"computerControl"]
    if extra_patterns:
        required.extend(extra_patterns)
    
    ok = True
    for pat in required:
        found = pat in data
        if not found:
            log(f"❌ asar 缺关键内容: {pat}")
            ok = False
    if ok:
        log(f"✅ asar 包含全部必需内容")
    return ok

def step4_restart_shengxing():
    """重启声行"""
    log("Step 4: 重启声行")
    exe = os.path.join(INSTALL_ROOT, "声行.exe")
    if not os.path.exists(exe):
        log(f"❌ {exe} 不存在")
        return False
    
    # 先 kill
    subprocess.run(["taskkill", "/IM", "声行.exe", "/F"], capture_output=True, timeout=5)
    time.sleep(1)
    
    # 启动
    subprocess.Popen([exe], creationflags=0x08000000)
    time.sleep(2)
    
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq 声行.exe"], capture_output=True)
    out = r.stdout.decode("gbk", errors="ignore")
    pids = [l.split()[1] for l in out.splitlines()[4:] if "声行" in l]
    log(f"✅ 声行已重启: {len(pids)} 个进程")
    return True

def main():
    global DEV_ROOT, INSTALL_ROOT, ASAR_PATH, FRONTEND_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev-root", default=DEV_ROOT)
    ap.add_argument("--install-root", default=INSTALL_ROOT)
    ap.add_argument("--restart", action="store_true", help="打完包自动重启声行")
    ap.add_argument("--force", action="store_true", help="不管时间差直接重打")
    ap.add_argument("--dry-run", action="store_true", help="只检查版本差")
    args = ap.parse_args()
    
    DEV_ROOT = args.dev_root
    INSTALL_ROOT = args.install_root
    ASAR_PATH = os.path.join(INSTALL_ROOT, "resources", "app.asar")
    FRONTEND_DIR = os.path.join(DEV_ROOT, "frontend")
    
    log("声行 build → asar 打包脚本")
    log(f"  dev:      {DEV_ROOT}")
    log(f"  install:  {INSTALL_ROOT}")
    log(f"  node:     {NODE_DIR or '(没找到！)'}")
    
    if args.dry_run:
        if needs_update():
            log("👉 需要更新（用 --force 或去掉 --dry-run 实际打包）")
        sys.exit(0)
    
    if not args.force and not needs_update():
        log("🎉 asar 已经是最新，无需重打")
        sys.exit(0)
    
    if not step1_vite_build(): sys.exit(1)
    if not step2_pack_asar():  sys.exit(1)
    if not step3_verify_asar(): sys.exit(1)
    if args.restart:
        if not step4_restart_shengxing(): sys.exit(1)
    
    log("🎉 build → asar 完成！")

if __name__ == "__main__":
    main()

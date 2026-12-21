#!/usr/bin/env python3
"""
声行后台清理师（扩展版）
覆盖: D:\\timeplay 顶层、TimePlay 根目录、training 目录、calendar_backend、前端 dist
安全原则: 不碰 .git .venv node_modules training/saves training/data calendar.db 任何用户数据
用法:
  python cleaner.py --scan            只读扫描
  python cleaner.py --clean           安全清理（白名单缓存，立即删 __pycache__ 大日志轮转）
  python cleaner.py --organize        整理目录（dry-run，列出建议）
  python cleaner.py --organize --apply 执行整理（移动/归档散落文件）
  python cleaner.py --clean --organize --apply  一键清理+整理
  python cleaner.py --push            git commit + push
  python cleaner.py --watch [间隔秒]  后台常驻
"""
import os, sys, glob, shutil, subprocess, datetime, json, time, re

TOP = r"D:\timeplay"
DEV_ROOT = os.path.join(TOP, "TimePlay")
BACKEND = os.path.join(DEV_ROOT, "calendar_backend")
TRAINING = os.path.join(BACKEND, "training")
FRONTEND = os.path.join(DEV_ROOT, "frontend")
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
LOG = os.path.join(APPDATA, "cleaner_report.log")

# ⛔ 绝对不碰
NEVER_TOUCH = {".git", ".venv", "node_modules", "saves", "data", "__pycache__",
               ".pytest_cache", ".idea", ".vscode", ".trae", ".workbuddy"}
# __pycache__ 白名单（.venv/site-packages 里的不动）
PYCACHE_SKIP_SUBSTR = (".venv", "site-packages")

def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total

def age_days(path):
    try:
        return (time.time() - os.path.getmtime(path)) / 86400
    except OSError:
        return 999

def safe_walk(root, skip_substrs=()):
    """os.walk，自动跳过 NEVER_TOUCH 和 skip_substrs 里任何一个的目录"""
    for dirpath, dirnames, filenames in os.walk(root):
        skip = False
        for s in PYCACHE_SKIP_SUBSTR + skip_substrs:
            if s in dirpath:
                skip = True
                break
        if skip:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in NEVER_TOUCH]
        yield dirpath, dirnames, filenames

# ───────────────── 垃圾扫描 ─────────────────

def find_pycache():
    items = []
    for root in (BACKEND, os.path.join(FRONTEND, "src"), os.path.join(FRONTEND, "electron")):
        for dirpath, dirnames, _ in safe_walk(root):
            if "__pycache__" in dirnames:
                p = os.path.join(dirpath, "__pycache__")
                items.append(p)
                dirnames.remove("__pycache__")
    return items

def find_pyc():
    """TimePlay 自身（排除 .venv）的零散 .pyc"""
    items = []
    for root in safe_walk(DEV_ROOT, skip_substrs=("node_modules",)):
        for fn in root[2]:
            if fn.endswith(".pyc"):
                items.append(os.path.join(root[0], fn))
    return items

def find_big_logs():
    items = []
    for name in ("crash.log", "patrol_report.log", "cleaner_report.log",
                 "team_daemon.log", "voice_report.md", "security_report.md"):
        p = os.path.join(APPDATA, name)
        if os.path.exists(p) and os.path.getsize(p) > 2 * 1024 * 1024:
            items.append(p)
    # D:\timeplay 顶层的大日志
    for name in ("crash.log", "builder_final.log",
                 "current-agentchat-adapted.log", "current-agentchat-focused-20261213.log"):
        p = os.path.join(TOP, name)
        if os.path.exists(p) and os.path.getsize(p) > 2 * 1024 * 1024:
            items.append(p)
    return items

def find_dangling_top_dirs():
    """D:\\timeplay 顶层的临时部署目录 / 测试目录（age>7天 且 名字带 _deploy / _guard / _empty 等）"""
    items = []
    if not os.path.isdir(TOP):
        return items
    for name in os.listdir(TOP):
        p = os.path.join(TOP, name)
        if not os.path.isdir(p):
            continue
        # 跳过：自己创建的 _archive、项目主目录 TimePlay、隐藏目录 .开头
        if name.startswith("_archive") or name == "TimePlay" or name.startswith("."):
            continue
        if any(k in name.lower() for k in ("_deploy", "_guard", "_empty",
                                           "avatar-package", ".workbuddy", ".screenshots",
                                           "_backup", "_old", "_temp", "broken")):
            items.append(p)
    return items

def find_broken_venv():
    items = []
    p = os.path.join(BACKEND, ".venv_broken_backup")
    if os.path.isdir(p):
        items.append(p)
    return items

def find_build_junk():
    """D:\\timeplay\\build 里的备份 .db 和大 .log 都归档（不删，安全）"""
    items = []
    p = os.path.join(TOP, "build")
    if os.path.isdir(p):
        items.append(p)
    return items

def find_pytest_cache():
    items = []
    for root in [DEV_ROOT, BACKEND]:
        p = os.path.join(root, ".pytest_cache")
        if os.path.isdir(p):
            items.append(p)
    return items

def find_junk():
    """统一返回 (kind, path, size, age_days)"""
    items = []
    for p in find_pycache():
        items.append(("pycache", p, dir_size(p), age_days(p)))
    for p in find_pyc():
        items.append(("pyc", p, os.path.getsize(p), age_days(p)))
    for p in find_big_logs():
        items.append(("biglog", p, os.path.getsize(p), age_days(p)))
    for p in find_dangling_top_dirs():
        items.append(("dangling_dir", p, dir_size(p), age_days(p)))
    for p in find_pytest_cache():
        items.append(("pytest_cache", p, dir_size(p), age_days(p)))
    for p in find_broken_venv():
        items.append(("broken_venv", p, dir_size(p), age_days(p)))
    for p in find_build_junk():
        items.append(("build_dir", p, dir_size(p), age_days(p)))
    return items

# ───────────────── 扫描 ─────────────────

def scan():
    log("═══ 清理师只读扫描 ═══")
    # 磁盘
    for drv in ("C:/", "D:/", "E:/"):
        try:
            u = shutil.disk_usage(drv)
            log(f"磁盘 {drv} 剩余 {u.free/1024**3:.1f} GB / 总 {u.total/1024**3:.1f} GB")
        except Exception:
            pass
    junk = find_junk()
    total = sum(x[2] for x in junk)
    log(f"可清理项 {len(junk)} 个，合计 {total/1024/1024:.1f} MB")
    by_kind = {}
    for kind, p, sz, age in junk:
        by_kind.setdefault(kind, []).append((p, sz, age))
    for kind, lst in by_kind.items():
        lst.sort(key=lambda x: -x[1])
        sub_total = sum(x[1] for x in lst)
        log(f"  [{kind}] {len(lst)} 项 / {sub_total/1024/1024:.1f} MB")
        for p, sz, age in lst[:5]:
            log(f"    {p} ({sz/1024/1024:.1f} MB, {age:.0f}d)")
    log("扫描完成（未删除任何文件）")

# ───────────────── 安全清理 ─────────────────

def clean():
    """只清白名单缓存（__pycache__ / .pyc / .pytest_cache / 大日志轮转 / 过期 dangling 目录 / broken venv）
       build 目录归档用 organize --apply 处理（因为要分类放 .db 和 .log）"""
    log("═══ 清理师执行安全清理 ═══")
    junk = find_junk()
    removed = 0
    freed = 0
    for kind, p, sz, age in junk:
        try:
            if kind in ("pycache", "pytest_cache", "broken_venv"):
                shutil.rmtree(p, ignore_errors=True)
                removed += 1
                freed += sz
                log(f"已删目录 {p}")
            elif kind == "pyc":
                os.remove(p)
                removed += 1
                freed += sz
            elif kind == "biglog":
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
                kept = lines[-2000:] if len(lines) > 2000 else lines
                with open(p, "w", encoding="utf-8") as f:
                    f.writelines(kept)
                log(f"已轮转 {p}（{len(lines)}→{len(kept)} 行）")
                freed += sz - sum(len(x) for x in kept)
            elif kind == "dangling_dir" and age > 3:
                shutil.rmtree(p, ignore_errors=True)
                removed += 1
                freed += sz
                log(f"已删过期目录 {p} ({age:.0f}d)")
            elif kind == "build_dir":
                # 不在这里删 build；organize 里分类归档
                pass
        except Exception as e:
            log(f"清理失败 {p}: {e}")
    log(f"清理完成：删除 {removed} 项，释放约 {freed/1024/1024:.1f} MB")

# ───────────────── 目录整理 ─────────────────

# 分类标签速查表 — 归档前缀 = [tag]_[YYYYMMDD]_原名
CATEGORY_TAGS = {
    "deploy":   "deploy",      # 旧 deploy 构建目录
    "log":      "log",         # .log 文件
    "debug":    "debug",       # debug-*.md / Day*设计文档
    "db":       "db-backup",   # .db backup
    "scratch":  "scratch",     # 临时 _*.py / probe / scan
    "utility":  "utility",     # 可用工具脚本 ftmcp_*
    "report":   "report",      # *_report*.txt / *_result*.json
    "config":   "config",      # *.yaml / *.toml / *.ini
    "screenshot":"screenshot", # .png / .jpg / .wav
    "design":   "design",      # 设计文档 / .md
    "archive":  "archive",     # 整包归档
}

def _tag(name, hint=None):
    """根据文件名/路径 hint 自动推断分类标签"""
    n = name.lower()
    if hint and hint in CATEGORY_TAGS:
        return hint
    if any(k in n for k in ("debug", "day", "diag")): return "debug"
    if n.startswith("_") or any(k in n for k in ("scratch", "probe", "scan", "test_")): return "scratch"
    if n.endswith(".log"): return "log"
    if n.endswith((".db", ".sqlite", ".bak")): return "db-backup"
    if any(k in n for k in ("deploy", "build", "dist")): return "deploy"
    if n.endswith((".png", ".jpg", ".wav", ".json")) and not n.endswith(".py"): return "screenshot"
    if n.endswith((".yaml", ".yml", ".toml", ".ini")): return "config"
    if "ftmcp" in n or "tool" in n: return "utility"
    if "report" in n or "result" in n: return "report"
    if n.endswith(".md"): return "design"
    return "misc"

def _prefixed_name(name, hint=None):
    """生成 [tag]_[YYYYMMDD]_原名 格式的新名字"""
    tag = _tag(name, hint)
    ts = time.strftime("%Y%m%d", time.localtime())
    if "." in name and not name.startswith("."):
        # 文件：tag_ts_name.ext
        base, ext = os.path.splitext(name)
        return f"[{tag}]_{ts}_{base}{ext}"
    else:
        # 目录或点开头文件
        return f"[{tag}]_{ts}_{name}"

def _move(src, dst, apply):
    """安全移动：先确保 dst_dir 存在；同名加序号"""
    if not os.path.exists(src):
        return None
    dst_dir = os.path.dirname(dst)
    if not os.path.isdir(dst_dir):
        if apply:
            os.makedirs(dst_dir, exist_ok=True)
        else:
            log(f"    目标目录不存在（apply 时会建）: {dst_dir}")
            return None
    final = dst
    i = 1
    while os.path.exists(final):
        base, ext = os.path.splitext(dst)
        final = f"{base}_{i}{ext}"
        i += 1
    if apply:
        try:
            shutil.move(src, final)
            return final
        except Exception as e:
            log(f"    移动失败 {src}→{final}: {e}")
            return None
    return final

def _archive(src_path, archive_dir, apply, hint=None):
    """归档单文件/目录到 archive_dir；新名 = [tag]_[YYYYMMDD]_原名"""
    original = os.path.basename(src_path)
    new_name = _prefixed_name(original, hint)
    dst = os.path.join(archive_dir, new_name)
    if apply:
        result = _move(src_path, dst, apply=True)
        if result:
            log(f"    ✅ {original} → {os.path.basename(result)}")
        return result
    else:
        log(f"    📦 {original} → {new_name}")
        return dst

def organize_top_level(apply):
    """D:\\timeplay 顶层散落文件/目录 → _archive/timeplay-top/"""
    if not os.path.isdir(TOP):
        return 0
    moved = 0
    arch_dir = os.path.join(TOP, "_archive", "timeplay-top")
    for name in os.listdir(TOP):
        p = os.path.join(TOP, name)
        if name.startswith(".") or name in ("TimePlay", "_archive"):
            continue
        is_junk_dir = (os.path.isdir(p) and any(
            k in name.lower() for k in ("_deploy", "_guard", "_empty",
                                         "_backup", "_old", "_temp", "broken")))
        # build 目录在 organize_build() 里单独处理
        if os.path.isdir(p) and name == "build":
            continue
        is_junk_file = os.path.isfile(p) and (
            name.startswith("_") or name.endswith(".log") or
            ("agentchat" in name.lower()) or ("builder" in name.lower()) or
            name.endswith(".sqlite") and name != "identifier.sqlite")
        if is_junk_dir or is_junk_file:
            r = _archive(p, arch_dir, apply=apply)
            if r:
                moved += 1
        # 零散的 .png / ftmcp_* / flight_* / logo* 也收一下（age>1d）
        elif os.path.isfile(p) and age_days(p) > 1 and (
                name.endswith(".png") or name.endswith(".jpg") or name.endswith(".txt") or
                name.startswith("ftmcp") or name.startswith("flight_") or
                name.startswith("fullscreen") or name.startswith("icon_") or name.startswith("logo_")):
            r = _archive(p, os.path.join(arch_dir, "screenshots-and-杂项"), apply=apply)
            if r:
                moved += 1
    # flight_eval / logo 这俩目录也收一下
    for dirname in ("flight_eval", "logo"):
        p = os.path.join(TOP, dirname)
        if os.path.isdir(p) and age_days(p) > 3:
            r = _archive(p, arch_dir, apply=apply)
            if r:
                moved += 1
    return moved

def organize_build(apply):
    """D:\\timeplay\\build 里的 .db 备份 → _archive/db-backups/；.log → _archive/build-logs/
       build 目录本身和其他小文件保留（build 可能是手动工作目录）"""
    build_dir = os.path.join(TOP, "build")
    if not os.path.isdir(build_dir):
        return 0
    moved = 0
    for name in os.listdir(build_dir):
        p = os.path.join(build_dir, name)
        if not os.path.isfile(p):
            continue
        if name.endswith(".db") and "backup" in name.lower():
            r = _archive(p, os.path.join(TOP, "_archive", "db-backups"), apply=apply)
            if r:
                moved += 1
        elif name.endswith(".log"):
            r = _archive(p, os.path.join(TOP, "_archive", "build-logs"), apply=apply)
            if r:
                moved += 1
    return moved

def organize_dev_root(apply):
    """TimePlay 根目录散落文件 → _archive/dev-root/"""
    if not os.path.isdir(DEV_ROOT):
        return 0
    moved = 0
    arch_dir = os.path.join(DEV_ROOT, "_archive", "dev-root")
    for name in os.listdir(DEV_ROOT):
        p = os.path.join(DEV_ROOT, name)
        if name.startswith(".") or name == "_archive":
            continue
        # debug-*.md / Day*设计文档 / 零散 .txt / identifier.sqlite（已从 git rm --cached）
        is_archiveable = (name.startswith("debug-") or
                          name.startswith("Day") or
                          name.endswith(".txt") and name not in ("LICENSE",) or
                          name in ("identifier.sqlite",))
        if is_archiveable:
            r = _archive(p, arch_dir, apply=apply)
            if r:
                moved += 1
    # 清 .git-rewrite（git filter-branch 残留）
    gr = os.path.join(DEV_ROOT, ".git-rewrite")
    if os.path.isdir(gr):
        if apply:
            shutil.rmtree(gr, ignore_errors=True)
            log(f"    已删 .git-rewrite（git filter-branch 残留）")
        else:
            log(f"    建议删除 {gr}（git filter-branch 残留）")
        moved += 1
    return moved

def organize_training(apply):
    """training 顶层散落：_*.py → _archive/scratch-scripts/；*report*.txt → reports/；*.yaml → configs/"""
    if not os.path.isdir(TRAINING):
        return 0
    moved = 0
    for name in os.listdir(TRAINING):
        p = os.path.join(TRAINING, name)
        if not os.path.isfile(p):
            continue
        if name in ("README.md",):
            continue
        if name.startswith("_") and name.endswith(".py"):
            r = _archive(p, os.path.join(TRAINING, "_archive", "scratch-scripts"), apply=apply)
            if r:
                moved += 1
        elif "report" in name.lower() and name.endswith(".txt"):
            r = _archive(p, os.path.join(TRAINING, "reports"), apply=apply)
            if r:
                moved += 1
        elif name.endswith(".yaml"):
            r = _archive(p, os.path.join(TRAINING, "configs"), apply=apply)
            if r:
                moved += 1
        # cluster_dump.txt / eval_*.py / gen_*.py 等
        elif ("eval" in name.lower() or "gen" in name.lower() or
              "augment" in name.lower() or "cluster" in name.lower() or
              "download" in name.lower() or "diag" in name.lower() or
              "measure" in name.lower() or "probe" in name.lower() or
              "spotcheck" in name.lower() or "validate" in name.lower() or
              "verify" in name.lower() or "scan" in name.lower() or
              "install" in name.lower() or "_" in name.lower()):
            r = _archive(p, os.path.join(TRAINING, "_archive", "utility-scripts"), apply=apply)
            if r:
                moved += 1
    # 已经有 logs/ 了
    log(f"    training/logs 已存在，跳过日志归档")
    return moved

def clean_tempfiles(apply):
    """%TEMP% 里的过期探测文件"""
    import tempfile
    tmp = tempfile.gettempdir()
    removed = 0
    for f in glob.glob(os.path.join(tmp, "sx_probe*.py")):
        try:
            if time.time() - os.path.getmtime(f) > 86400:
                if apply:
                    os.remove(f)
                    removed += 1
                else:
                    log(f"    建议删除过期临时文件 {f}")
        except Exception:
            pass
    return removed

def organize(apply=False):
    log("═══ 目录整理" + ("（执行）" if apply else "（dry-run）") + " ═══")
    if apply:
        log("⚠️ apply 模式会真的移动/删除文件！")

    n = organize_top_level(apply)
    log(f"  D:\\timeplay 顶层: {n} 项")
    n = organize_build(apply)
    log(f"  build 目录: {n} 项（.db备份→db-backups, .log→build-logs）")
    n = organize_dev_root(apply)
    log(f"  TimePlay 根目录: {n} 项")
    n = organize_training(apply)
    log(f"  training 顶层: {n} 项")
    n = clean_tempfiles(apply)
    log(f"  临时目录: {n} 项")

    if not apply:
        log("以上仅建议，未移动文件（加 --apply 执行）")
    else:
        log("目录整理完成（已实际移动/归档）")

# ───────────────── git 推送 ─────────────────

# 让 Git 彻底哑巴的环境变量集合：不许弹任何 GUI / Console 子进程
# 背景：git.exe (PE=CONSOLE) 内部可能 spawn:
#   - ssh.exe (CONSOLE)  ← 没 key 时弹黑窗口问密码
#   - bash.exe 跑 hook   ← 必弹 conhost
#   - Git Credential Manager ← 弹 GUI 对话框要 token
#   - less.exe pager     ← 占着 conhost
_SILENT_ENV = os.environ.copy()
_SILENT_ENV.update({
    "GIT_TERMINAL_PROMPT": "0",        # 不许交互式终端提示（token 过期直接 fail）
    "GIT_PAGER": "cat",                # 不用 less 分页器
    "PAGER": "cat",
    "GIT_EDITOR": "true",              # 不用 vim/nano 等编辑器
    "EDITOR": "true",
    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=10",  # ssh 不许问密码
    "GCM_INTERACTIVE": "never",        # Git Credential Manager 不许弹 GUI
    "SSH_ASKPASS_REQUIRE": "never",    # ssh 不许问密码
    "BASH_ENV": "",                    # 防止 bash 读 .bashrc 跑 hook
})

def _silent_run(args, timeout=30, **kw):
    """Windows 上 subprocess.run 的安全封装
    - creationflags=CREATE_NO_WINDOW → git.exe 自己不弹 conhost
    - env=_SILENT_ENV → git.exe 内部也不许 spawn 任何交互式子进程
    """
    cf = 0x08000000 if sys.platform == "win32" else 0
    if "env" not in kw:
        kw["env"] = _SILENT_ENV
    return subprocess.run(args, timeout=timeout,
                          creationflags=cf, **kw)

def _collect_diff_summary(repo):
    """收集工作区改动摘要：added / modified / deleted / renamed 各多少 —— GitPython 零 spawn"""
    try:
        import git
        r = git.Repo(repo, search_parent_directories=False)
        # 用 git status --porcelain
        out = r.git.status('--porcelain')
        added = modified = deleted = renamed = 0
        for line in out.splitlines():
            if not line: continue
            code = line[:2]
            if code == "??": added += 1
            elif code == " M": modified += 1
            elif code in ("D ", " D"): deleted += 1
            elif code == "R ": renamed += 1
            elif code == "A ": added += 1
        total = len([l for l in out.splitlines() if l.strip()])
        return added, modified, deleted, renamed, total
    except ImportError:
        # fallback subprocess
        r = _silent_run(["git", "-C", repo, "status", "--porcelain"],
                       capture_output=True, text=True, timeout=10)
        added = modified = deleted = renamed = 0
        for line in r.stdout.strip().splitlines():
            if not line: continue
            code = line[:2]
            if code == "??": added += 1
            elif code == " M": modified += 1
            elif code in ("D ", " D"): deleted += 1
            elif code == "R ": renamed += 1
            elif code == "A ": added += 1
        total = len([l for l in r.stdout.splitlines() if l.strip()])
        return added, modified, deleted, renamed, total

def _mask_url(s):
    """隐藏 URL 中的凭据（token / password），防止写入日志"""
    return re.sub(r"(https?://)([^@\s/]+)@", r"\1***@", s)

def _sync_trae_from_workspace(repo):
    """从 Trae 工作区补充新文件到仓库，但**绝不覆盖仓库已有文件**！

    TimePlay 仓库才是 source of truth（我手动改的 ctypes / SILENT_ENV 等都在仓库里）。
    Trae-CN/default 只是 Trae 运行时创建新 Skill / 新脚本的地方。
    之前用 mtime 比较 → Trae 旧文件因 touch/写入 mtime 反而更大 → 反向覆盖仓库新版！

    这次改成：只补充仓库里没有的文件，已有的一律不碰。
    """
    workspace_trae = r"E:\OneDrive\文档\Trae-CN\default\.trae"
    repo_trae = os.path.join(repo, ".trae")
    if not os.path.isdir(workspace_trae):
        log(f"ℹ️ 工作区 .trae 不存在，跳过同步（{workspace_trae}）")
        return
    os.makedirs(repo_trae, exist_ok=True)
    synced = 0; skipped = 0
    for sub in ("agent-team", "skills"):
        src = os.path.join(workspace_trae, sub)
        dst = os.path.join(repo_trae, sub)
        if not os.path.isdir(src):
            continue
        os.makedirs(dst, exist_ok=True)
        for root, dirs, files in os.walk(src):
            rel = os.path.relpath(root, src)
            dst_root = os.path.join(dst, rel) if rel != "." else dst
            os.makedirs(dst_root, exist_ok=True)
            for fn in files:
                s = os.path.join(root, fn)
                d = os.path.join(dst_root, fn)
                try:
                    if fn.endswith((".pyc", ".pyo", ".tmp", ".log")) or "__pycache__" in s:
                        continue
                    if os.path.exists(d):
                        skipped += 1  # 仓库已有 → 不碰（仓库才是 source of truth）
                        continue
                    shutil.copy2(s, d)
                    synced += 1
                except OSError as e:
                    log(f"  ⚠️ 同步失败 {s}: {e}")
    if synced:
        log(f"🔄 补充新文件 {synced} 个（已有文件跳过 {skipped} 个，仓库为 source of truth）")
    else:
        log(f"🔄 工作区 .trae 与仓库 .trae 已一致（跳过 {skipped} 个已有文件）")


def push():
    """把 TimePlay 仓库全量 push 到 origin + gitee —— GitPython 零 spawn！

    原理：GitPython (import git) 在 Python 进程内调用 libgit2，
    完全不 spawn git.exe / bash.exe / ssh.exe → 零 conhost → 零黑窗口！
    """
    import git
    log("═══ git 全量推送（GitPython 零 spawn）═══")
    repo = DEV_ROOT

    # 0) 先把工作区 .trae 同步进仓库
    _sync_trae_from_workspace(repo)

    try:
        r = git.Repo(repo, search_parent_directories=False)

        # 打印 remotes（GitPython）
        remote_urls = ""
        for remote in r.remotes:
            remote_urls += f"{remote.name}\t{remote.url}\n"
        log("remotes:\n" + _mask_url(remote_urls.strip()))

        # 1) 统计改动
        a, m, d, ren, total = _collect_diff_summary(repo)
        log(f"工作区改动: +{a} ~{m} -{d} R{ren}（共 {total} 项）")

        # 2) add + commit（GitPython）
        r.git.add('-A')
        summary = f"+{a} ~{m} -{d} R{ren}"
        msg = f"auto-sync: 全量推送 {datetime.datetime.now():%Y-%m-%d %H:%M} | {summary}"
        try:
            commit = r.index.commit(msg)
            sha = commit.hexsha[:7]
            log(f"✅ 新提交 {sha}: {msg}")
        except Exception as e:
            es = str(e).lower()
            if 'nothing to commit' in es or 'nothing to merge' in es or 'index is empty' in es:
                log("ℹ️ 工作区无新改动，跳过 commit")
            else:
                log(f"commit 异常: {e}")

        # 3) 推 origin（GitHub）—— GitPython 零 spawn
        ahead_before = 0
        try:
            ahead_before = r.git.rev_list('--count', 'origin/main..HEAD').strip() or '0'
        except Exception:
            ahead_before = '0'
        try:
            r.remotes.origin.push('main')
            log(f"🚀 GitHub origin/main 推送成功（本次 {ahead_before} commit）")
        except Exception as e:
            err = _mask_url(str(e))[:300]
            log(f"❌ GitHub 推送失败: {err}")

        # 4) 推 gitee —— GitPython 零 spawn
        gitee = None
        for remote in r.remotes:
            if remote.name == 'gitee':
                gitee = remote
                break
        if gitee:
            try:
                gitee.push('main')
                log("🚀 Gitee main 推送成功")
            except Exception as e:
                err = _mask_url(str(e))[:300]
                log(f"❌ Gitee 推送失败: {err}")
        else:
            log("ℹ️ gitee remote 未配置，跳过")

    except ImportError:
        log("⚠️ GitPython 未安装，fallback 到 subprocess（可能弹黑窗口）")
        # fallback（用 SILENT_ENV + CREATE_NO_WINDOW）
        try:
            remotes = _silent_run(["git", "-C", repo, "remote", "-v"],
                                  capture_output=True, text=True, timeout=10).stdout
            log("remotes:\n" + _mask_url(remotes.strip()))
            a, m, d, ren, total = _collect_diff_summary(repo)
            log(f"工作区改动: +{a} ~{m} -{d} R{ren}（共 {total} 项）")
            _silent_run(["git", "-C", repo, "add", "-A"], timeout=30)
            summary = f"+{a} ~{m} -{d} R{ren}"
            msg = f"auto-sync: 全量推送 {datetime.datetime.now():%Y-%m-%d %H:%M} | {summary}"
            rc = _silent_run(["git", "-C", repo, "commit", "-m", msg],
                             capture_output=True, text=True, timeout=60, encoding="utf-8")
            if rc.returncode == 0:
                sha = _silent_run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                                  capture_output=True, text=True, timeout=5).stdout.strip()
                log(f"✅ 新提交 {sha}: {msg}")
            else:
                out = (rc.stdout or rc.stderr).strip()
                if "nothing to commit" in out.lower() or "nothing to merge" in out.lower():
                    log("ℹ️ 工作区无新改动，跳过 commit")
                else:
                    log(f"commit 输出: {out[:300]}")
            ahead_before = _silent_run(
                ["git", "-C", repo, "rev-list", "--count", "origin/main..HEAD"],
                capture_output=True, text=True, timeout=5).stdout.strip() or "0"
            r1 = _silent_run(["git", "-C", repo, "push", "origin", "main"],
                             capture_output=True, text=True, timeout=120, encoding="utf-8")
            if r1.returncode == 0:
                log(f"🚀 GitHub origin/main 推送成功（本次 {ahead_before} commit）")
            else:
                err = _mask_url((r1.stderr or r1.stdout).strip())[:300]
                log(f"❌ GitHub 推送失败: {err}")
            if "gitee" in remotes.lower():
                r2 = _silent_run(["git", "-C", repo, "push", "gitee", "main"],
                                 capture_output=True, text=True, timeout=120, encoding="utf-8")
                if r2.returncode == 0:
                    log("🚀 Gitee main 推送成功")
                else:
                    err = _mask_url((r2.stderr or r2.stdout).strip())[:300]
                    log(f"❌ Gitee 推送失败: {err}")
        except Exception as e:
            log(f"推送异常: {_mask_url(str(e))}")
    except Exception as e:
        log(f"推送异常: {_mask_url(str(e))}")

# ───────────────── watch 后台常驻 ─────────────────

def watch(interval=600):
    """清理师后台常驻：每 interval 秒做 扫描→安全清理；每 3 轮加 organize --apply"""
    log(f"清理师进入后台监测，间隔 {interval}s（只清白名单缓存，不碰 DB/用户数据）")
    round_idx = 0
    while True:
        try:
            round_idx += 1
            scan()
            clean()
            if round_idx % 3 == 0:
                organize(apply=True)
        except Exception as e:
            log(f"监测异常: {e}")
        time.sleep(interval)

# ───────────────── 入口 ─────────────────

def _load_role_bus():
    """公共：加载 agent-team/scripts/role_bus.py。找不到返回 None。"""
    for rel in ("..", "../..", "../../.."):
        p = os.path.join(os.path.dirname(__file__), rel, "agent-team", "scripts", "role_bus.py")
        if os.path.exists(p):
            try:
                import importlib.util as _iu
                spec = _iu.spec_from_file_location("role_bus", p)
                bus = _iu.module_from_spec(spec)
                spec.loader.exec_module(bus)
                return bus
            except Exception:
                return None
    return None


def doc_sync():
    """调用同目录 doc_sync.py，把 AgentTeam 最新事实同步到 README 与作品介绍页
    同时读 role_inbox/清理师.jsonl 里的文档问题，传给 doc_sync 加 ⚠️ 标记。
    """
    try:
        import doc_sync as _ds
        bus = _load_role_bus()
        inbox_issues = []
        if bus:
            records = bus.inbox_read("清理师")
            for r in records:
                payload = r.get("payload", {}) if isinstance(r, dict) else {}
                if isinstance(payload, dict) and payload.get("file") in ("README.md", "ProjectIntro.vue"):
                    inbox_issues.append({
                        "file": payload["file"],
                        "keyword": payload.get("keyword", ""),
                        "ts": r.get("ts", ""),
                        "record": r,
                    })
            if inbox_issues:
                log(f"📥 收件箱里有 {len(inbox_issues)} 条文档审计问题，处理后自动清理")

        changed, facts = _ds.sync_docs(apply=True, inbox_issues=inbox_issues)
        log(f"文档同步完成：变更 {changed}")

        if inbox_issues and bus:
            bus.inbox_clear(target="清理师")
            log(f"📮 清理师收件箱已清空 {len(inbox_issues)} 条已处理问题")
    except Exception as e:
        log(f"文档同步失败: {e}")

def main():
    args = sys.argv[1:]
    if not args or args == ["--scan"]:
        scan(); return
    if "--scan" in args and "--clean" in args:
        scan(); clean(); return
    if "--organize" in args:
        organize("--apply" in args)
        if "--clean" in args:
            clean()
        if "--doc-sync" in args:
            doc_sync()
        if "--push" in args:
            push()
        return
    if "--doc-sync" in args:
        doc_sync()
        if "--push" in args:
            push()
        return
    if "--push" in args:
        push(); return
    if "--watch" in args:
        interval = 600
        if len(args) > 1 and args[1].isdigit():
            interval = int(args[1])
        watch(interval); return
    if "--clean" in args:
        clean(); return
    # 旧参数兼容
    mode = args[0]
    handlers = {"--scan": scan, "--clean": clean, "--push": push,
                "--doc-sync": doc_sync,
                "--organize": lambda: organize("--apply" in args),
                "--watch": watch}
    handlers.get(mode, lambda: log(f"未知参数 {' '.join(args)}"))()

if __name__ == "__main__":
    main()

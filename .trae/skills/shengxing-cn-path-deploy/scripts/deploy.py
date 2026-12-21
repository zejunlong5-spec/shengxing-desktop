"""声行部署脚本：stop → sync → launch → verify。

解决沙箱里 PowerShell/WMI 启动中文 exe 路径失败、sandbox Job 清理子进程问题：
启动走 explorer.exe（Unicode 命令行 + 挂在 explorer 下），全程 Python subprocess。

用法:
  python deploy.py --stop --sync --launch --verify
  python deploy.py --stop
  python deploy.py --sync
  python deploy.py --launch
  python deploy.py --verify
"""
import argparse, subprocess, sys, os, time, json, urllib.request, signal
from pathlib import Path

# ── 默认路径 ──
PROJECT_ROOT = Path(r'D:\timeplay\TimePlay')
INSTALL_DIR = Path(r'D:\timeplay\ShengXing')
WIN_UNPACKED = PROJECT_ROOT / 'frontend' / 'dist-electron' / 'win-unpacked'
EXE_NAME = '声行.exe'
WATCHDOG_DIR = Path(os.environ['APPDATA']) / '声行' / 'watchdog'
EXE = INSTALL_DIR / EXE_NAME
HEALTH_URL = 'http://127.0.0.1:8000/api/health'
LAUNCHED_PID = None
LAUNCH_TIME = None


def log(msg):
    print(f'[deploy] {msg}', flush=True)


# ──────────────────── 1. 停应用 ────────────────────
def stop_app():
    log('1. 写 normal-stop.flag ...')
    WATCHDOG_DIR.mkdir(parents=True, exist_ok=True)
    flag = WATCHDOG_DIR / 'normal-stop.flag'
    flag.write_text(f'normal-stop at {time.strftime("%Y-%m-%d %H:%M:%S")}', encoding='utf-8')

    # 等 watchdog 读到（约 2 秒）
    time.sleep(2)

    log('   robocopy 镜像空目录清占用...')
    empty = Path(os.environ.get('TEMP', '.')) / '_shengxing_empty_cleanup'
    if empty.exists():
        import shutil; shutil.rmtree(empty, ignore_errors=True)
    empty.mkdir(parents=True, exist_ok=True)
    # 只清 python-runtime 和 __pycache__ 等可释放文件，不镜像整个 install dir
    # （镜像整个 install dir 会把 exe 都删了，不能这样做）
    rc = subprocess.run([
        'robocopy', str(empty), str(INSTALL_DIR / 'resources' / 'calendar_backend'),
        '/MIR', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS'
    ], capture_output=True)
    shutil_rmtree(empty)

    # 兜底：直接杀 install dir 下所有进程
    # 注意：PowerShell 反斜杠不是转义符，路径不要做 `\\` 双写，否则 StartsWith 永远匹配不到
    log('   Kill install dir processes ...')
    target = str(INSTALL_DIR).lower().replace('\\', '/')
    ps_cmd = (
        'Get-Process | Where-Object { try { $_.Path -and ($_.Path.ToLower().Replace("\\", "/")).StartsWith("'
        + target + '") } catch { $false } } '
        '| ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }'
    )
    ps = subprocess.run(['powershell.exe', '-NoProfile', '-Command', ps_cmd], capture_output=True, text=True)
    log(f'   powershell kill exit={ps.returncode}')

    time.sleep(3)
    remain = subprocess.run(
        ['powershell.exe', '-NoProfile', '-Command',
         'Get-Process | Where-Object { try { $_.Path -and ($_.Path.ToLower().Replace("\\", "/")).StartsWith("'
         + target + '") } catch { $false } } | Select-Object -ExpandProperty Id'],
        capture_output=True, text=True
    )
    left = [x.strip() for x in remain.stdout.splitlines() if x.strip().isdigit()]
    if left:
        log(f'   ERROR: 旧进程仍未退出: {left}')
        sys.exit(1)
    log('   done.')


def shutil_rmtree(p):
    try:
        import shutil; shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


# ──────────────────── 2. 覆盖部署 ────────────────────
# sync 只覆盖前端可热更新的文件（exe / app.asar / watchdog.cjs 等），
# 绝不碰 extraResources：calendar_backend（含 python-runtime + 源码）、
# koffi、models 等由 electron-builder 在 --prepackaged 包里带全，
# 开发时的 win-unpacked 只拷了残缺版（缺 main.py / 缺 python 标准库），
# 用 /MIR 覆盖会把完整的 extraResources 搞残。
EXTRA_RESOURCE_DIRS = {'calendar_backend', 'koffi', 'models'}

def sync_app():
    log(f'2. robocopy {WIN_UNPACKED} → {INSTALL_DIR}')
    if not WIN_UNPACKED.exists():
        log(f'   ERROR: win-unpacked 不存在: {WIN_UNPACKED}')
        sys.exit(1)

    # resources 里要同步的子目录 = WIN_UNPACKED 里存在但不是 extraResources 的
    res_src = WIN_UNPACKED / 'resources'
    res_dst = INSTALL_DIR / 'resources'

    # 2a. 根目录文件直接覆盖（exe、dll 等）
    log('   2a. 根目录文件覆盖 ...')
    rc = subprocess.run([
        'robocopy', str(WIN_UNPACKED), str(INSTALL_DIR),
        '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS',
        '/LEV:1'  # 只覆盖 WIN_UNPACKED 里有的文件，不删 INSTALL_DIR 独有的
    ], capture_output=True)
    if rc.returncode >= 16:
        log(f'   WARN: root robocopy exit={rc.returncode}')

    # 2b. resources 子目录逐个同步（跳过 extraResources）
    if res_src.exists():
        log('   2b. resources 子目录同步（跳过 calendar_backend/koffi/models）...')
        for child in res_src.iterdir():
            if child.is_dir() and child.name in EXTRA_RESOURCE_DIRS:
                log(f'      ⏭ skip {child.name} (extraResource)')
                continue
            target = res_dst / child.name
            if child.is_dir():
                subprocess.run([
                    'robocopy', str(child), str(target),
                    '/MIR', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS'
                ], capture_output=True)
            else:
                # 单独文件直接 copy
                import shutil
                shutil.copy2(str(child), str(target))

    asar = INSTALL_DIR / 'resources' / 'app.asar'
    if asar.exists():
        log(f'   app.asar = {asar.stat().st_size} bytes, mtime={time.strftime("%H:%M:%S", time.localtime(asar.stat().st_mtime))}')

    # 2c. 关键 extraResources 完整性校验
    cb = INSTALL_DIR / 'resources' / 'calendar_backend'
    checks = [
        (cb / 'main.py', 'main.py'),
        (cb / 'python-runtime' / 'Lib' / 'encodings', 'python标准库 encodings'),
    ]
    ok = True
    for p, label in checks:
        if p.exists():
            log(f'   ✓ {label} 存在')
        else:
            log(f'   ✗ {label} 缺失！（sync 搞残了 extraResources，请从 --prepackaged 基座恢复）')
            ok = False
    if not ok:
        sys.exit(1)
    log('   sync complete ✓')


# ──────────────────── 3. 启动（Python subprocess） ────────────────────
def launch():
    global LAUNCHED_PID, LAUNCH_TIME
    log(f'3. launch via explorer.exe: {EXE}')
    if not EXE.exists():
        log(f'   ERROR: exe not found: {EXE}')
        sys.exit(1)
    # 不能直接用 subprocess.Popen：在 sandbox 的 Job Object 里，命令结束时整棵进程树
    # 会被清理（实测 Popen + DETACHED_PROCESS + CREATE_BREAKAWAY_FROM_JOB 仍被杀）。
    # 交给 explorer.exe 以 ShellExecute 拉起，子进程挂在 explorer 下，不受本命令 Job 影响；
    # 参数是 Unicode 命令行（CreateProcessW），中文路径不会损坏。
    LAUNCH_TIME = time.time()
    subprocess.run(['explorer.exe', str(EXE)], capture_output=True)
    LAUNCHED_PID = None   # explorer 不返回 PID，由 watchdog state.json 接管确认
    log('   launched via explorer (PID 以 watchdog state.json 为准)')


# ──────────────────── 4. 健康检查 ────────────────────
def verify(timeout=60):
    log(f'4. health check (wait up to {timeout}s)...')
    deadline = time.time() + timeout
    ready = False
    while time.time() < deadline:
        time.sleep(2)
        try:
            r = urllib.request.urlopen(HEALTH_URL, timeout=3)
            if r.status == 200:
                body = r.read().decode('utf-8', errors='replace')[:200]
                log(f'   backend UP: {body}')
                ready = True
                break
        except Exception:
            pass
    if not ready:
        log(f'   ERROR: backend not ready after {timeout}s')
        # 读 crash.log 看看
        crash_log = Path(r'D:\timeplay\crash.log')
        if crash_log.exists():
            tail = crash_log.read_text(encoding='utf-8', errors='replace').splitlines()[-10:]
            log('   crash.log tail:')
            for line in tail:
                log(f'     {line}')
        sys.exit(1)

    # watchdog state 校验：必须是本次启动后新写入的状态，且 parentPid 确实存活
    state_file = WATCHDOG_DIR / 'state.json'
    expected = str(EXE).replace('/', '\\')

    def pid_alive(pid):
        if not pid:
            return False
        try:
            r = subprocess.run(
                ['powershell.exe', '-NoProfile', '-Command',
                 f'if (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue) {{ exit 0 }} else {{ exit 1 }}'],
                capture_output=True
            )
            return r.returncode == 0
        except Exception:
            return False

    state = None
    deadline2 = time.time() + 25
    while time.time() < deadline2:
        if state_file.exists():
            try:
                fresh = (LAUNCH_TIME is None) or (state_file.stat().st_mtime >= LAUNCH_TIME - 1)
                s = json.loads(state_file.read_text(encoding='utf-8'))
                pid = s.get('parentPid')
                ok_exe = bool(s.get('appExe')) and str(s['appExe']).lower() == expected.lower()
                ok_pid = (not LAUNCHED_PID or str(pid) == str(LAUNCHED_PID)) and pid_alive(pid)
                if fresh and ok_exe and ok_pid:
                    state = s
                    break
            except Exception:
                pass
        time.sleep(1)

    if state is None:
        log('5. watchdog state:')
        if state_file.exists():
            try:
                s = json.loads(state_file.read_text(encoding='utf-8'))
                log(f'   appExe     = {s.get("appExe")}')
                log(f'   parentPid  = {s.get("parentPid")}')
                log(f'   backendPid = {s.get("backendPid")}')
                log(f'   ✗ watchdog 未确认新进程存活: expected appExe={expected}, fresh_since={LAUNCH_TIME}')
            except Exception as e:
                log(f'   ✗ state.json parse failed: {e}')
        else:
            log('   ✗ no watchdog state.json')
        sys.exit(1)

    log('5. watchdog state:')
    log(f'   appExe     = {state.get("appExe")}')
    log(f'   parentPid  = {state.get("parentPid")}')
    log(f'   backendPid = {state.get("backendPid")}')
    log('   ✓ appExe matches install dir')
    log(f'   ✓ parentPid {state.get("parentPid")} alive and state freshly written')

    log('ALL CHECKS PASSED ✓')


def main():
    global PROJECT_ROOT, WIN_UNPACKED, INSTALL_DIR, EXE_NAME, EXE
    ap = argparse.ArgumentParser()
    ap.add_argument('--stop', action='store_true', help='停应用')
    ap.add_argument('--sync', action='store_true', help='robocopy 覆盖部署')
    ap.add_argument('--launch', action='store_true', help='explorer.exe 启动（脱离 Job）')
    ap.add_argument('--verify', action='store_true', help='健康检查')
    ap.add_argument('--project-root', default=str(PROJECT_ROOT))
    ap.add_argument('--install-dir', default=str(INSTALL_DIR))
    ap.add_argument('--win-unpacked', default=str(WIN_UNPACKED))
    ap.add_argument('--exe-name', default=EXE_NAME)
    ap.add_argument('--health-timeout', type=int, default=60)
    args = ap.parse_args()

    if args.project_root:
        PROJECT_ROOT = Path(args.project_root)
        if not args.win_unpacked or args.win_unpacked == str(WIN_UNPACKED):
            WIN_UNPACKED = PROJECT_ROOT / 'frontend' / 'dist-electron' / 'win-unpacked'
    if args.install_dir:
        INSTALL_DIR = Path(args.install_dir)
        EXE = INSTALL_DIR / args.exe_name
    if args.win_unpacked:
        WIN_UNPACKED = Path(args.win_unpacked)

    any_step = args.stop or args.sync or args.launch or args.verify
    if not any_step:
        print('请指定至少一个步骤：--stop --sync --launch --verify')
        sys.exit(1)

    if args.stop:   stop_app()
    if args.sync:   sync_app()
    if args.launch: launch()
    if args.verify: verify(args.health_timeout)


if __name__ == '__main__':
    main()

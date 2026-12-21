"""手动组装 win-unpacked：electron runtime + dist + electron main + extraResources → asar。

用于绕过 electron-builder 的 NSIS 网络超时（Timeout awaiting 'request' / ECONNRESET）。

用法:
  python manual-build-win-unpacked.py [--exe-name 声行.exe] [--project-root D:\\timeplay\\TimePlay]
"""
import argparse, sys, shutil, subprocess
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project-root', default=r'D:\timeplay\TimePlay')
    ap.add_argument('--exe-name', default='声行.exe')
    ap.add_argument('--python-runtime', default=r'D:\timeplay\build\package-python-runtime')
    args = ap.parse_args()

    PR = Path(args.project_root)
    FRONT = PR / 'frontend'
    ELECTRON_DIST = FRONT / 'node_modules' / 'electron' / 'dist'
    DIST = FRONT / 'dist'
    ELECTRON_SRC = FRONT / 'electron'
    OUT = FRONT / 'dist-electron' / 'win-unpacked'
    CAL_BACKEND = PR / 'calendar_backend'
    PY_RUNTIME = Path(args.python_runtime)
    EXE_NAME = args.exe_name

    if not ELECTRON_DIST.exists():
        print(f'ERROR: electron dist not found: {ELECTRON_DIST}')
        sys.exit(1)
    if not DIST.exists():
        print(f'ERROR: vite dist not found: {DIST}')
        sys.exit(1)
    if not ELECTRON_SRC.exists():
        print(f'ERROR: electron source not found: {ELECTRON_SRC}')
        sys.exit(1)

    # ── 1. Clean + copy electron runtime ──
    print('[1] clean outdir + copy electron runtime...')
    if OUT.exists():
        shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for f in ELECTRON_DIST.iterdir():
        dst = OUT / f.name
        if f.is_dir():
            shutil.copytree(f, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(f, dst)
    # Rename electron.exe
    exe_src = OUT / 'electron.exe'
    exe_dst = OUT / EXE_NAME
    if exe_src.exists():
        if exe_dst.exists():
            exe_dst.unlink()
        exe_src.rename(exe_dst)
    print(f'    → {exe_dst} ({exe_dst.stat().st_size} bytes)')

    # ── 2. Resources ──
    RES = OUT / 'resources'
    RES.mkdir(exist_ok=True)
    default = RES / 'default_app.asar'
    if default.exists():
        default.unlink()

    # ── 3. Build app.asar (dist + electron/ + package.json) ──
    APP_TMP = OUT / '_app_tmp'
    if APP_TMP.exists():
        shutil.rmtree(APP_TMP, ignore_errors=True)
    APP_TMP.mkdir()

    print('[2] copy dist/...')
    shutil.copytree(DIST, APP_TMP / 'dist', dirs_exist_ok=True)

    print('[3] copy electron/...')
    for f in ELECTRON_SRC.rglob('*'):
        if f.is_file() and f.suffix in {'.test.cjs', '.test.js', '.test.mjs'}:
            continue
        if f.name.startswith('test_'):
            continue
        rel = f.relative_to(ELECTRON_SRC)
        dst = APP_TMP / 'electron' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file():
            shutil.copy2(f, dst)

    shutil.copy2(FRONT / 'package.json', APP_TMP / 'package.json')

    # Readability：主进程网页阅读器运行时从 app.asar/node_modules/@mozilla/readability/Readability.js
    # 读取（main.cjs READABILITY_PATH）。漏打会让「朗读剪贴板网址 / 读网页」报「阅读器组件缺失」。
    READABILITY_SRC = FRONT / 'node_modules' / '@mozilla' / 'readability'
    READABILITY_DST = APP_TMP / 'node_modules' / '@mozilla' / 'readability'
    READABILITY_DST.mkdir(parents=True, exist_ok=True)
    for rf in ('Readability.js', 'package.json'):
        if (READABILITY_SRC / rf).exists():
            shutil.copy2(READABILITY_SRC / rf, READABILITY_DST / rf)
    print('    + node_modules/@mozilla/readability')

    ASAR = FRONT / 'node_modules' / '.bin' / 'asar.cmd'
    if not ASAR.exists():
        print(f'ERROR: asar not found at {ASAR}')
        sys.exit(1)
    ASAR_OUT = RES / 'app.asar'
    print(f'[4] asar pack → {ASAR_OUT}')
    r = subprocess.run([str(ASAR), 'pack', str(APP_TMP), str(ASAR_OUT)],
                       capture_output=True, text=True)
    print(f'    asar exit={r.returncode}')
    if r.stdout:
        print(f'    {r.stdout.strip()[:200]}')
    if r.stderr:
        print(f'    ERR {r.stderr.strip()[:200]}')
    if r.returncode != 0:
        sys.exit(1)
    shutil.rmtree(APP_TMP, ignore_errors=True)

    # ── 4. extraResources ──
    print('[5] extraResources...')

    # koffi.node
    KOFFI = FRONT / 'node_modules' / '@koromix' / 'koffi-win32-x64' / 'win32_x64' / 'koffi.node'
    if KOFFI.exists():
        koffi_dir = RES / 'koffi' / 'win32_x64'
        koffi_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(KOFFI, koffi_dir / 'koffi.node')
        print('    + koffi.node')

    # watchdog.cjs
    WD = ELECTRON_SRC / 'watchdog.cjs'
    if WD.exists():
        shutil.copy2(WD, RES / 'watchdog.cjs')
        print('    + watchdog.cjs')

    # calendar_backend
    CB_DST = RES / 'calendar_backend'
    if CB_DST.exists():
        shutil.rmtree(CB_DST, ignore_errors=True)
    def skip(p, names):
        skip_dirs = {'__pycache__', '.venv', '.venv_broken_backup', 'training',
                     'tests', '.pytest_cache', 'saves', 'audio', 'test_audio',
                     'captures', 'models', 'net_test.txt'}
        skip_files = {'.env', '.env.production', '.env.example'}
        for n in names[:]:
            np = Path(p) / n
            if np.is_dir() and n in skip_dirs:
                names.remove(n)
            elif np.is_file():
                low = n.lower()
                if any(low.endswith(e) for e in ('.pyc', '.log', '.bak', '.db', '.db-wal',
                                                   '.db-shm', '.sqlite', '.sqlite3', '.sqlite-',
                                                   '.wav', '.mp3', '.m4a', '.webm', '.zip')):
                    names.remove(n)
                elif n in skip_files or low.startswith('.env'):
                    names.remove(n)
        return set()
    if CAL_BACKEND.exists():
        shutil.copytree(CAL_BACKEND, CB_DST, ignore=skip)
        # remove .env files
        for env in CB_DST.rglob('.env*'):
            env.unlink(missing_ok=True)
        print(f'    + calendar_backend')

    # python-runtime
    PR_DST = CB_DST / 'python-runtime'
    if PR_DST.exists():
        shutil.rmtree(PR_DST, ignore_errors=True)
    if PY_RUNTIME.exists():
        shutil.copytree(
            PY_RUNTIME, PR_DST,
            ignore=shutil.ignore_patterns('pip', 'pip-*.dist-info',
                                           'setuptools', 'setuptools-*.dist-info',
                                           'tests', 'test')
        )
        for pyc in PR_DST.rglob('*.pyc'):
            pyc.unlink(missing_ok=True)
        for pyc_dir in PR_DST.rglob('__pycache__'):
            shutil.rmtree(pyc_dir, ignore_errors=True)
        print(f'    + python-runtime')

    # icon
    icon_src = PR.parent / 'assets' / 'app-icon.ico'
    icon_dst = OUT / 'app-icon.ico'
    if icon_src.exists() and not icon_dst.exists():
        shutil.copy2(icon_src, icon_dst)

    # ── 5. 验证 ──
    asar_size = ASAR_OUT.stat().st_size
    total = sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file())
    print(f'\n[DONE] win-unpacked = {OUT}')
    print(f'       files = {sum(1 for _ in OUT.rglob("*") if _.is_file())}')
    print(f'       total = {total/1024/1024:.1f} MB')
    print(f'       asar  = {asar_size/1024/1024:.1f} MB')
    print(f'\n下一步: python scripts/deploy.py --sync --launch --verify')


if __name__ == '__main__':
    main()

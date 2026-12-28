# release.ps1 - ShengXing MANUAL quick-sync (local verification only)
#
# WARNING (2026-12-28 audit #10): this script hand-packs app.asar from
# dist + electron + package.json only. It does NOT include node_modules,
# so anything reading ../node_modules at runtime (e.g. the web reader's
# @mozilla/readability, koffi JS layer) will be missing in the result.
# For any package that leaves this machine, use electron-builder instead:
#     cd frontend; npm run dist:win
# See docs/打包发布清单.md (release checklist) before shipping anything.
#
# Safety changes vs the old version:
#   - No longer kills every node/python process on the machine; only
#     processes whose path/command line clearly belong to ShengXing,
#     listed first and confirmed interactively (unless -Force).
#   - Backend sync copies the full runtime tree with an explicit
#     exclusion list (db/.env/tests/training/models/...), instead of
#     hard-coding only 2 files and silently drifting from source.
#   - Runs tools/check-release.py afterwards (report only, deletes nothing).
#
# Usage:
#   .\release.ps1                 # interactive confirmations
#   .\release.ps1 -Force          # skip confirmations (still scoped kill)
#   .\release.ps1 -SkipLaunch -SkipQuickTest
param(
  [string]$DevRoot  = 'D:\timeplay\TimePlay',
  [string]$ProdRoot = 'D:\timeplay\ShengXing',
  [string]$NodeExe  = '',
  [string]$HandImage = '',        # optional jpg for sign quick test; empty = skip
  [switch]$Force,
  [switch]$SkipKill,
  [switch]$SkipLaunch,
  [switch]$SkipQuickTest
)
$ErrorActionPreference = 'Continue'
$Frontend = Join-Path $DevRoot 'frontend'
$Backend  = Join-Path $DevRoot 'calendar_backend'
$ProdBackend = Join-Path $ProdRoot 'resources\calendar_backend'

function Confirm-Step([string]$Message) {
  if ($Force) { return $true }
  $answer = Read-Host "$Message [y/N]"
  return ($answer -eq 'y' -or $answer -eq 'Y')
}

# Resolve node.exe: explicit param > PATH > Trae bundled node (newest)
if (-not $NodeExe) {
  $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
  if ($cmd) { $NodeExe = $cmd.Source }
}
if (-not $NodeExe) {
  $nodeRoot = Join-Path $env:USERPROFILE '.trae-cn\binaries\node\versions'
  if (Test-Path -LiteralPath $nodeRoot) {
    $nodeDir = Get-ChildItem $nodeRoot -Directory |
      Sort-Object { [version]$_.Name } -Descending |
      Select-Object -First 1 -ExpandProperty FullName
    if ($nodeDir) { $NodeExe = Join-Path $nodeDir 'node.exe' }
  }
}
if (-not $NodeExe -or -not (Test-Path -LiteralPath $NodeExe)) {
  Write-Host 'FAIL node.exe not found; pass -NodeExe <path>' -ForegroundColor Red
  exit 1
}

Write-Host '=== ShengXing Release (manual sync, local only) ===' -ForegroundColor Cyan
Write-Host 'Reminder: distributable builds must come from electron-builder (npm run dist:win).' -ForegroundColor Yellow
if (-not (Confirm-Step 'Continue with MANUAL asar pack anyway?')) {
  Write-Host 'Aborted. Use: cd frontend; npm run dist:win' -ForegroundColor Yellow
  exit 0
}

# 1. Stop ONLY ShengXing-related processes (never blanket-kill node/python)
Write-Host '[1/6] stop ShengXing processes...' -ForegroundColor Yellow
if ($SkipKill) {
  Write-Host '  skipped (-SkipKill)'
} else {
  $candidates = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
      $_.Name -in @('node.exe','python.exe','pythonw.exe') -and (
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($ProdRoot, [StringComparison]::OrdinalIgnoreCase)) -or
        ($_.CommandLine -and $_.CommandLine -match 'ShengXing|calendar_backend')
      )
    }
  if (-not $candidates) {
    Write-Host '  none found'
  } else {
    $candidates | ForEach-Object {
      Write-Host ("  PID {0} {1} :: {2}" -f $_.ProcessId, $_.Name, $_.CommandLine)
    }
    if (Confirm-Step 'Stop the processes listed above?') {
      $candidates | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
      }
      Start-Sleep -Seconds 2
      Write-Host '  OK' -ForegroundColor Green
    } else {
      Write-Host '  kept running; file locks may make later steps fail' -ForegroundColor Yellow
    }
  }
}

# 2. vite build
Write-Host '[2/6] vite build...' -ForegroundColor Yellow
Push-Location $Frontend
try {
  & $NodeExe node_modules\vite\bin\vite.js build 2>&1 | Select-Object -Last 3
  if ($LASTEXITCODE -ne 0) { throw "vite build failed ($LASTEXITCODE)" }
} finally { Pop-Location }
Write-Host '  OK' -ForegroundColor Green

# 3. Manual asar pack (see header warning: no node_modules inside)
Write-Host '[3/6] asar pack (manual, no node_modules)...' -ForegroundColor Yellow
$AsarSrc = Join-Path $env:TEMP 'shengxing-asar-src'
if (Test-Path -LiteralPath $AsarSrc) {
  # Only ever delete our own fixed temp dir, never a user-supplied path.
  if ($AsarSrc.StartsWith($env:TEMP, [StringComparison]::OrdinalIgnoreCase)) {
    Remove-Item -Recurse -Force -LiteralPath $AsarSrc
  } else { throw "refusing to delete unexpected path: $AsarSrc" }
}
New-Item -ItemType Directory -Path $AsarSrc | Out-Null
Copy-Item -Recurse (Join-Path $Frontend 'dist')     $AsarSrc
Copy-Item -Recurse (Join-Path $Frontend 'electron') $AsarSrc
Copy-Item (Join-Path $Frontend 'package.json') (Join-Path $AsarSrc 'package.json')
# Drop test files from the manual pack (builder excludes them too)
Get-ChildItem $AsarSrc -Recurse -File -Include '*.test.cjs','*.test.js','*.test.mjs' |
  Remove-Item -Force -ErrorAction SilentlyContinue
$asarOut = Join-Path $ProdRoot 'resources\app.asar'
& $NodeExe (Join-Path $Frontend 'node_modules\@electron\asar\bin\asar.mjs') pack $AsarSrc $asarOut
if ($LASTEXITCODE -ne 0) { throw "asar pack failed ($LASTEXITCODE)" }
$mb = [math]::Round((Get-Item -LiteralPath $asarOut).Length / 1MB, 1)
Write-Host "  OK ($mb MB)" -ForegroundColor Green

# 4. Sync Python backend: full runtime tree, explicit exclusions.
#    Mirrors electron-builder.yml extraResources filters. Models and
#    python-runtime are NOT synced here (size / builder-managed), and
#    real data (*.db, .env) must never be copied into the package.
Write-Host '[4/6] sync Python backend (with exclusion list)...' -ForegroundColor Yellow
$excludeDirs  = @('tests','training','__pycache__','.pytest_cache','.venv',
                  '.venv_broken_backup','models','python-runtime','funasr_runtime',
                  'saves','audio','test_audio','captures')
$excludeFiles = @('requirements-dev.txt','pytest.ini','net_test.txt')
$copied = 0
Get-ChildItem -LiteralPath $Backend -Recurse -File | ForEach-Object {
  $rel = $_.FullName.Substring($Backend.Length).TrimStart('\')
  $parts = $rel -split '\\'
  if ($parts | Where-Object { $excludeDirs -contains $_ }) { return }
  if ($_.Name -like '*.db*' -or $_.Name -like '*.sqlite*' -or
      $_.Name -like '.env*' -or $_.Name -like '*.log' -or
      $_.Name -like '*.bak' -or $_.Name -like '*.pyc') { return }
  if ($excludeFiles -contains $_.Name) { return }
  $dest = Join-Path $ProdBackend $rel
  $destDir = Split-Path -Parent $dest
  if (-not (Test-Path -LiteralPath $destDir)) {
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
  }
  Copy-Item -Force -LiteralPath $_.FullName -Destination $dest
  $script:copied++
}
Write-Host "  OK ($copied files; models/python-runtime/db/.env/tests/training excluded)" -ForegroundColor Green

# 5. Read-only release check + optional sign quick test
Write-Host '[5/6] check-release (report only)...' -ForegroundColor Yellow
$PyRuntime = Join-Path $ProdBackend 'python-runtime\python.exe'
$checkScript = Join-Path $DevRoot 'tools\check-release.py'
if ((Test-Path -LiteralPath $PyRuntime) -and (Test-Path -LiteralPath $checkScript)) {
  & $PyRuntime $checkScript $ProdRoot
  if ($LASTEXITCODE -eq 1) {
    Write-Host '  FAIL sensitive files in package - do NOT distribute. See docs checklist.' -ForegroundColor Red
  }
} else {
  Write-Host '  skipped (python-runtime or tools\check-release.py not found)'
}
if (-not $SkipQuickTest -and $HandImage -and (Test-Path -LiteralPath $HandImage) -and
    (Test-Path -LiteralPath $PyRuntime)) {
  Write-Host '  sign quick test...' -ForegroundColor Yellow
  $env:SHENGXING_HAND_IMAGE = $HandImage
  & $PyRuntime -c @'
import os, sys, base64
sys.path.insert(0, r"D:\timeplay\ShengXing\resources\calendar_backend")
import sign_hands, cv2
sign_hands._probe()
frame = cv2.imread(os.environ["SHENGXING_HAND_IMAGE"])
_, buf = cv2.imencode(".jpg", frame)
r = sign_hands.detect_hands(base64.b64encode(buf).decode())
for h in sign_hands.classify_gesture(r):
    print(f"  {h['zh']} ({h['label']})")
'@ 2>&1 | Select-Object -Last 5
} else {
  Write-Host '  sign quick test skipped (pass -HandImage <jpg> to enable)'
}

# 6. Launch
if ($SkipLaunch) {
  Write-Host '[6/6] launch skipped (-SkipLaunch)'
} else {
  Write-Host '[6/6] launch...' -ForegroundColor Yellow
  Start-Process -FilePath (Join-Path $ProdRoot '声行.exe') -WindowStyle Minimized
  Start-Sleep -Seconds 7
  Write-Host '  OK' -ForegroundColor Green
}

Write-Host '=== Done (manual sync; builder build still required for distribution) ===' -ForegroundColor Cyan

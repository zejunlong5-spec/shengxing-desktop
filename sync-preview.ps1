# sync-preview.ps1
# Sync source changes into the preview build at D:\timeplay\build\preview\win-unpacked
#   - Frontend: optionally vite build, then repack app.asar with the latest dist
#     (app.asar.unpacked / node_modules are preserved; only dist is replaced)
#   - Backend:  robocopy *.py (excludes .venv / __pycache__ / *.db / *.log / saves),
#     then clears __pycache__ so modules reload on next app start
# Safe: never touches calendar.db or .venv. Restart the preview app after syncing.
#
# Usage (double-click sync-preview.bat, or run from shell):
#   .\sync-preview.ps1                 # build frontend + sync both
#   .\sync-preview.ps1 -SkipBuild      # skip vite build, sync using current dist (fast)
#   .\sync-preview.ps1 -BackendOnly    # sync backend only
#   .\sync-preview.ps1 -FrontendOnly   # sync frontend only
param(
  [switch]$SkipBuild,
  [switch]$FrontendOnly,
  [switch]$BackendOnly
)
$ErrorActionPreference = 'Stop'

$root     = 'D:\timeplay\TimePlay'
$frontend = Join-Path $root 'frontend'
$preview  = 'D:\timeplay\build\preview\win-unpacked\resources'
$appAsar  = Join-Path $preview 'app.asar'
$srcDist  = Join-Path $frontend 'dist'
$beSrc    = Join-Path $root 'calendar_backend'
$beDst    = Join-Path $preview 'calendar_backend'

# --- Locate node (bundled with Trae) ---
$nodeRoot = Join-Path $env:USERPROFILE '.trae-cn\binaries\node\versions'
if (-not (Test-Path $nodeRoot)) { throw "Trae node not found: $nodeRoot" }
$nodeDir = Get-ChildItem $nodeRoot -Directory | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1 -ExpandProperty FullName
$env:Path = "$nodeDir;$env:Path"
Write-Host "node: $nodeDir"

# --- Frontend ---
if (-not $BackendOnly) {
  if (-not (Test-Path $appAsar)) { throw "app.asar not found: $appAsar" }

  if (-not $SkipBuild) {
    Write-Host "`n[vite build] building frontend..."
    Push-Location $frontend
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "vite build failed" }
    Pop-Location
  } else {
    Write-Host "`n[vite build] -SkipBuild set, using current dist"
  }
  if (-not (Test-Path $srcDist)) { throw "dist not found: $srcDist (drop -SkipBuild to build first)" }

  Write-Host "`n[asar] syncing dist -> app.asar ..."
  & node (Join-Path $root 'tools\sync-asar.js') $srcDist $appAsar
  if ($LASTEXITCODE -ne 0) { throw "asar sync failed (see above)" }
}

# --- Backend ---
if (-not $FrontendOnly) {
  if (-not (Test-Path $beDst)) { throw "preview backend dir not found: $beDst" }
  Write-Host "`n[backend] syncing .py -> preview (excluding .venv/__pycache__/*.db/*.log/saves) ..."
  # robocopy exit codes 0..7 = success; >=8 = error
  robocopy $beSrc $beDst /E /XD .venv __pycache__ saves .pytest_cache /XF *.pyc *.pyo *.db *.log /NFL /NDL /NJH /NJS /NP
  if ($LASTEXITCODE -ge 8) { throw "backend sync failed (robocopy exit $LASTEXITCODE)" }
  Write-Host "[backend] clearing __pycache__ ..."
  Get-ChildItem $beDst -Recurse -Directory -Filter __pycache__ -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
}

Write-Host "`n=== sync done ==="
Write-Host "Fully close the preview app and reopen it for changes to take effect."

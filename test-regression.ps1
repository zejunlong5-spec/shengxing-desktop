# test-regression.ps1
# Run ShengXing backend + frontend regression tests. No live backend required.
#
# Usage:
#   .\test-regression.ps1
#   .\test-regression.ps1 -BackendOnly
#   .\test-regression.ps1 -FrontendOnly
#
# Suites: backend pytest + frontend Vitest (src) + pet Vitest (electron/pet)
#         + Electron main-process node:test.
# Known failures (2026-12-28 audit #15, see docs (test matrix doc)):
#   Electron 38 cases, 2 platform-coupled failures on Linux
#   (computerControl path joining; screenRecorder top-level require electron).
#   Do not mask them by weakening assertions.
param(
  [switch]$BackendOnly,
  [switch]$FrontendOnly
)
$ErrorActionPreference = 'Stop'

# Windows PowerShell 5 can wrap ordinary native stderr output as
# NativeCommandError. Expected stack traces must not stop the script before
# the real process exit code is checked.
function Invoke-NativeRegressionCommand {
  param([scriptblock]$Command)
  $previous = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try { & $Command } finally { $ErrorActionPreference = $previous }
}

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root 'calendar_backend'
$frontend = Join-Path $root 'frontend'
$failed = $false

if (-not $FrontendOnly) {
  Write-Host "`n=== [1/2] backend pytest ===" -ForegroundColor Cyan
  $python = Join-Path $backend '.venv\Scripts\python.exe'
  if (-not (Test-Path -LiteralPath $python)) {
    Write-Host "FAIL backend virtualenv not found: $python" -ForegroundColor Red
    $failed = $true
  } else {
    Push-Location $backend
    try {
      Invoke-NativeRegressionCommand { & $python -m pytest -q }
      if ($LASTEXITCODE -ne 0) { $failed = $true }
    } finally {
      Pop-Location
    }
  }
}

if (-not $BackendOnly) {
  Write-Host "`n=== frontend Vitest ===" -ForegroundColor Cyan
  $nodeRoot = Join-Path $env:USERPROFILE '.trae-cn\binaries\node\versions'
  if (Test-Path -LiteralPath $nodeRoot) {
    $nodeDir = Get-ChildItem $nodeRoot -Directory |
      Sort-Object { [version]$_.Name } -Descending |
      Select-Object -First 1 -ExpandProperty FullName
    $env:Path = "$nodeDir;$env:Path"
  }
  if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Write-Host 'FAIL npm.cmd not found; install Node.js or add it to PATH' -ForegroundColor Red
    $failed = $true
  } else {
    Push-Location $frontend
    try {
      Invoke-NativeRegressionCommand { & npm.cmd test }
      if ($LASTEXITCODE -ne 0) { $failed = $true }
      Write-Host "`n=== Electron pet Vitest (electron/pet) ===" -ForegroundColor Cyan
      Invoke-NativeRegressionCommand { & npm.cmd run test:pet }
      if ($LASTEXITCODE -ne 0) { $failed = $true }
      Write-Host "`n=== Electron main-process node:test ===" -ForegroundColor Cyan
      Invoke-NativeRegressionCommand { & npm.cmd run test:electron }
      if ($LASTEXITCODE -ne 0) { $failed = $true }
    } finally {
      Pop-Location
    }
  }
}

if ($failed) {
  Write-Host "`n=== REGRESSION FAILED - see output above ===" -ForegroundColor Red
  exit 1
}

Write-Host "`n=== ALL REGRESSION TESTS PASSED ===" -ForegroundColor Green
exit 0

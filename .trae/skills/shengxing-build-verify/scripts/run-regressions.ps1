param(
  [string]$ProjectRoot = 'D:\timeplay\TimePlay',
  [string]$ScriptsDir,
  [switch]$SkipBusiness,
  [switch]$SkipTts,
  [switch]$SkipWatchdog,
  [switch]$SkipHighlights
)

# Runs all offline regression suites. ASCII-only for Windows PowerShell 5.
$ErrorActionPreference = 'Continue'
if (-not $ScriptsDir) { $ScriptsDir = $PSScriptRoot }
if (-not $ScriptsDir -and $MyInvocation.MyCommand.Path) {
  $ScriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if (-not $ScriptsDir -or -not (Test-Path $ScriptsDir)) {
  throw "Cannot resolve scripts directory. Pass -ScriptsDir '<skill-folder>\scripts' explicitly."
}
$scriptsDir = $ScriptsDir

function Resolve-Node {
  $candidate = 'D:\libretv\node\node.exe'
  if (Test-Path $candidate) { return $candidate }
  $cmd = Get-Command node.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  throw 'node.exe not found (checked D:\libretv\node and PATH)'
}

function Resolve-Python([string]$backend) {
  $candidate = Join-Path $backend '.venv\Scripts\python.exe'
  if (Test-Path $candidate) { return $candidate }
  $cmd = Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  throw "python.exe not found and $candidate missing"
}

$node = Resolve-Node
$backend = Join-Path $ProjectRoot 'calendar_backend'
$python = Resolve-Python $backend
$results = New-Object System.Collections.ArrayList

function Invoke-Suite([string]$name, [string]$file, [string]$exe, [string[]]$arguments) {
  Write-Host ''
  Write-Host "===== $name =====" -ForegroundColor Cyan
  if (-not (Test-Path $file)) {
    Write-Host "FAIL $name : missing $file" -ForegroundColor Red
    [void]$results.Add([pscustomobject]@{ Name = $name; Code = 1 })
    return
  }
  & $exe @arguments
  $code = $LASTEXITCODE
  if ($null -eq $code) { $code = 0 }
  [void]$results.Add([pscustomobject]@{ Name = $name; Code = [int]$code })
  if ($code -eq 0) { Write-Host "SUITE_OK $name" -ForegroundColor Green }
  else { Write-Host "SUITE_FAIL $name exit=$code" -ForegroundColor Red }
}

if (-not $SkipBusiness) {
  Invoke-Suite 'business (stop phrases + clipboard)' `
    (Join-Path $scriptsDir 'business-regression.mjs') `
    $node @((Join-Path $scriptsDir 'business-regression.mjs'), '--frontend', (Join-Path $ProjectRoot 'frontend'))
}

if (-not $SkipWatchdog) {
  Invoke-Suite 'watchdog branches' `
    (Join-Path $scriptsDir 'watchdog-regression.mjs') `
    $node @((Join-Path $scriptsDir 'watchdog-regression.mjs'), '--watchdog', (Join-Path $ProjectRoot 'frontend\electron\watchdog.cjs'))
}

if (-not $SkipTts) {
  $env:PYTHONIOENCODING = 'utf-8'
  $env:PYTHONUTF8 = '1'
  Invoke-Suite 'tts (offline fakes)' `
    (Join-Path $scriptsDir 'tts-regression.py') `
    $python @((Join-Path $scriptsDir 'tts-regression.py'), $backend)
}

if (-not $SkipHighlights) {
  $env:PYTHONIOENCODING = 'utf-8'
  $env:PYTHONUTF8 = '1'
  Push-Location $backend
  try {
    # Run the repository backend suite so confirmation and other production
    # contracts evolve with the code; keep only extra probes in this skill.
    $highlightTests = @(
    (Join-Path $backend 'tests'),
    (Join-Path $scriptsDir 'test_computer_control_nlu.py'),
    (Join-Path $scriptsDir 'test_agent_computer_and_fallback.py')
  ) | Where-Object { Test-Path $_ }
  Invoke-Suite 'highlights backend (dialogue/offline/router/computer)' `
    (Join-Path $backend 'tests\test_dialogue_state.py') `
    $python (@('-m', 'pytest') + $highlightTests + @('-q'))
  # The train filter test also exists in the repository; run this extra copy
  # separately to avoid pytest module-name collision.
  $trainFilterTest = Join-Path $scriptsDir 'test_train_filters.py'
  if (Test-Path $trainFilterTest) {
    Invoke-Suite 'train filters extra probe' `
      $trainFilterTest `
      $python @('-m', 'pytest', $trainFilterTest, '-q', '--import-mode=importlib')
  }
  Invoke-Suite 'computer control main/IPC safety' `
    (Join-Path $scriptsDir 'computer-control.test.cjs') `
    $node @('--test', (Join-Path $scriptsDir 'computer-control.test.cjs'))

  Invoke-Suite 'computer action frontend' `
    (Join-Path $scriptsDir 'computer-action-frontend.test.mjs') `
    $node @('--test', (Join-Path $scriptsDir 'computer-action-frontend.test.mjs'))

  Invoke-Suite 'briefing scheduler' `
    (Join-Path $scriptsDir 'briefing-scheduler.test.mjs') `
    $node @('--test', (Join-Path $scriptsDir 'briefing-scheduler.test.mjs'))

  Invoke-Suite 'stats formatting' `
    (Join-Path $scriptsDir 'stats-format.test.mjs') `
    $node @('--test', (Join-Path $scriptsDir 'stats-format.test.mjs'))
  } finally {
    Pop-Location
  }
}

Write-Host ''
Write-Host '===== SUMMARY =====' -ForegroundColor Cyan
if ($results.Count -eq 0) {
  Write-Host 'REGRESSION_RESULT=FAIL (no suites executed)' -ForegroundColor Red
  $global:LASTEXITCODE = 1
  if ($MyInvocation.InvocationName -notin @('.', '&')) { exit 1 }
  return
}
$failed = @($results | Where-Object { $_.Code -ne 0 })
foreach ($r in $results) {
  $color = if ($r.Code -eq 0) { 'Green' } else { 'Red' }
  Write-Host ("{0,-40} exit={1}" -f $r.Name, $r.Code) -ForegroundColor $color
}

if ($failed.Count -gt 0) {
  Write-Host "REGRESSION_RESULT=FAIL ($($failed.Count)/$($results.Count) suites failed)" -ForegroundColor Red
  $global:LASTEXITCODE = 1
  if ($MyInvocation.InvocationName -notin @('.', '&')) { exit 1 }
  return
}

Write-Host "REGRESSION_RESULT=PASS ($($results.Count) suites)" -ForegroundColor Green
$global:LASTEXITCODE = 0
if ($MyInvocation.InvocationName -notin @('.', '&')) { exit 0 }

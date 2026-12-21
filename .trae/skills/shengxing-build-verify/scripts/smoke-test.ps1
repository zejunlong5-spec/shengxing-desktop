param(
  [switch]$Build,
  [switch]$Vite,
  [switch]$CrashTest,
  [switch]$SkipFrontendCheck,
  [switch]$VerifyOnly,
  [switch]$RequireFreshDist,
  [string]$ProjectRoot = 'D:\timeplay\TimePlay',
  [string]$OutDir = 'D:\timeplay\build\preview\win-unpacked',
  [string]$BuilderConfig = 'electron-builder.preview.yml',
  [string]$SkillScriptsDir = '',
  [int]$Port = 8000,
  [int]$DebugPort = 0
)

# ShengXing Electron build + smoke verification.
# ASCII-only on purpose: Windows PowerShell 5 misreads UTF-8-no-BOM script literals.

# Keep native stderr (electron-builder writes some to stderr) from becoming a
# terminating error in Windows PowerShell 5; validate exit codes explicitly.
$ErrorActionPreference = 'Continue'
$frontend = Join-Path $ProjectRoot 'frontend'
$crashLog = 'D:\timeplay\crash.log'
$buildDir = 'D:\timeplay\build'
if (-not $SkillScriptsDir) {
  if ($PSScriptRoot) { $SkillScriptsDir = $PSScriptRoot }
  else { throw 'SkillScriptsDir is required when running via a scriptblock (PSScriptRoot is empty)' }
}

function Step($m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "PASS: $m" -ForegroundColor Green }
function Warn($m) { Write-Host "WARN: $m" -ForegroundColor Yellow }

function Test-PortUp {
  $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  return [bool]$c
}

function Wait-PortUp([int]$Seconds) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-PortUp) { return $true }
    Start-Sleep -Seconds 2
  }
  return $false
}

function Wait-PortFree([int]$Seconds) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    if (-not (Test-PortUp)) { return $true }
    Start-Sleep -Seconds 1
  }
  return $false
}

function Test-PidAlive($pidValue) {
  if (-not $pidValue) { return $false }
  try { Get-Process -Id ([int]$pidValue) -ErrorAction Stop | Out-Null; return $true }
  catch { return $false }
}

function Get-NewestFileTime([string]$root) {
  if (-not (Test-Path $root)) { return [datetime]::MinValue }
  $newest = [datetime]::MinValue
  $stack = New-Object System.Collections.Stack
  $stack.Push($root)
  while ($stack.Count -gt 0) {
    $dir = $stack.Pop()
    Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue | ForEach-Object {
      if ($_.PSIsContainer) {
        if ($_.Name -notin @('node_modules', '.git', '__pycache__', '.vite')) {
          $stack.Push($_.FullName)
        }
      } elseif ($_.LastWriteTime -gt $newest) {
        $newest = $_.LastWriteTime
      }
    }
  }
  return $newest
}

function Assert-RunningInstanceMatchesOutDir {
  # Multiple release directories (preview/r8) share the same userData and singleton
  # lock. Checking the wrong OutDir can otherwise "prove" a fix while the visible
  # window is running another package.
  $running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and ($_.CommandLine -notmatch '--type=') -and
    ($_.CommandLine -notmatch 'watchdog\.cjs') -and
    $_.ExecutablePath -and
    (
      $_.Name -eq 'electron.exe' -or
      ($_.ExecutablePath -match '(?i)\\win-unpacked\\[^\\]+\.exe$')
    )
  })
  if ($running.Count -eq 0) { Ok 'no running ShengXing main instance'; return }
  $other = @($running | Where-Object {
    -not ($_.ExecutablePath.StartsWith($OutDir, [StringComparison]::OrdinalIgnoreCase))
  })
  foreach ($p in $running) { Step ("Running main PID={0}: {1}" -f $p.ProcessId, $p.ExecutablePath) }
  if ($other.Count -gt 0) {
    $actual = $other[0].ExecutablePath
    if ($VerifyOnly) {
      throw "running instance is outside OutDir: $actual. Pass the matching -ProjectRoot/-OutDir, or close it before verifying this package."
    }
    Warn "another ShengXing instance is running outside OutDir: $actual"
  } else {
    Ok 'running main executable matches OutDir'
  }
}

function Invoke-FrontendArtifactCheck([bool]$freshBuild) {
  if ($SkipFrontendCheck) { Warn 'frontend artifact checks skipped by request'; return }
  $asar = Join-Path $OutDir 'resources\app.asar'
  if (-not (Test-Path $asar)) { throw "frontend artifact check: missing $asar" }
  $verifier = Join-Path $SkillScriptsDir 'verify-frontend-artifacts.cjs'
  if (-not (Test-Path $verifier)) { throw "frontend verifier missing: $verifier" }
  $asarModule = Join-Path $ProjectRoot 'frontend\node_modules\@electron\asar'
  $nodeExe = 'node'
  $candidateNode = 'D:\libretv\node\node.exe'
  if (Test-Path $candidateNode) { $nodeExe = $candidateNode }
  $verifyArgs = @($verifier, '--asar', $asar, '--asar-module', $asarModule)
  if ($freshBuild -or $RequireFreshDist) {
    $verifyArgs += @('--source-frontend', $frontend, '--require-fresh-dist')
  }
  Step 'Verifying packaged frontend contains current layout/chat fixes'
  & $nodeExe @verifyArgs
  if ($LASTEXITCODE -ne 0) {
    throw 'frontend artifact verification failed; do not ship this package (see FAIL lines above)'
  }
  Ok 'packaged frontend artifact checks passed'
}

# Locate watchdog state without hard-coding the Chinese APPDATA folder name.
function Find-WatchdogState {
  $candidates = @()
  $dirs = @(Get-ChildItem $env:APPDATA -Directory -ErrorAction SilentlyContinue)
  foreach ($d in $dirs) {
    $sf = Join-Path $d.FullName 'watchdog\state.json'
    if (Test-Path $sf) {
      try { $j = Get-Content $sf -Raw | ConvertFrom-Json } catch { continue }
      if ($j.appExe -and ($j.appExe -like '*timeplay*')) {
        $candidates += [pscustomobject]@{
          File = $sf
          Dir  = Split-Path $sf -Parent
          Data = $j
        }
      }
    }
  }
  if ($candidates.Count -eq 0) { return $null }
  return ($candidates | Sort-Object { (Get-Item $_.File).LastWriteTime } -Descending | Select-Object -First 1)
}

function Read-State($wd) {
  if (-not $wd) { return $null }
  try { return (Get-Content $wd.File -Raw | ConvertFrom-Json) } catch { return $null }
}

function Stop-ShengXing {
  Step 'Stopping app and preventing watchdog restart'
  $wd = Find-WatchdogState
  if ($wd) {
    # normal-stop.flag must exist BEFORE killing the parent, otherwise watchdog restarts it.
    try { Set-Content -Path (Join-Path $wd.Dir 'normal-stop.flag') -Value ([string](Get-Date).Ticks) -Encoding ASCII } catch {}
    $st = Read-State $wd
    if ($st.parentPid) {
      try { Stop-Process -Id ([int]$st.parentPid) -Force -ErrorAction SilentlyContinue } catch {}
    }
    if ($st.backendPid) {
      & taskkill.exe /PID ([int]$st.backendPid) /T /F 2>$null | Out-Null
    }
  }
  Start-Sleep -Seconds 3

  # Kill ALL main instances of this project, packaged or dev. They share the same
  # single-instance lock: a dev electron.exe left running makes the packaged launch
  # merely focus the old window and exit, invalidating the smoke test.
  $rootEsc = [regex]::Escape($ProjectRoot)
  $all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
  $mains = $all | Where-Object {
    $_.CommandLine -and ($_.CommandLine -notmatch '--type=') -and
    (
      ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($OutDir, [StringComparison]::OrdinalIgnoreCase)) -or
      ($_.Name -eq 'electron.exe' -and $_.CommandLine -match $rootEsc)
    )
  }
  foreach ($m in $mains) {
    Step ("Killing main PID={0} ({1})" -f $m.ProcessId, $m.Name)
    & taskkill.exe /PID $m.ProcessId /T /F 2>$null | Out-Null
  }
  # Kill leftover watchdog node/electron processes for this project explicitly.
  $watchdogs = $all | Where-Object {
    $_.CommandLine -and ($_.CommandLine -match 'watchdog\.cjs') -and
    (
      ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($OutDir, [StringComparison]::OrdinalIgnoreCase)) -or
      ($_.Name -in @('electron.exe', 'node.exe') -and $_.CommandLine -match $rootEsc)
    )
  }
  foreach ($w in $watchdogs) {
    try { Stop-Process -Id $w.ProcessId -Force -ErrorAction SilentlyContinue } catch {}
  }

  if (-not (Wait-PortFree 25)) { Warn "Port $Port still busy; build may fail if backend files are locked" }
  else { Ok "Port $Port released" }
}

function Clear-OutDir {
  if (-not (Test-Path $OutDir)) { return }
  Step 'Mirroring empty dir to clean long-path win-unpacked'
  $empty = Join-Path $env:TEMP ('empty_' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Force -Path $empty | Out-Null
  & robocopy.exe $empty $OutDir /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
  $rc = $LASTEXITCODE
  Remove-Item $empty -Recurse -Force -ErrorAction SilentlyContinue
  if ($rc -ge 8) { throw "robocopy failed with exit code $rc" }
  Remove-Item $OutDir -Recurse -Force -ErrorAction SilentlyContinue
}

function Invoke-Builder {
  Step 'Building with electron-builder'
  if (-not (Test-Path $buildDir)) { New-Item -ItemType Directory -Force -Path $buildDir | Out-Null }
  $nodeDir = 'D:\libretv\node'
  if (Test-Path (Join-Path $nodeDir 'node.exe')) { $env:PATH = "$nodeDir;" + $env:PATH }
  $env:ELECTRON_BUILDER_BINARIES_MIRROR = 'https://npmmirror.com/mirrors/electron-builder-binaries/'
  $env:ELECTRON_MIRROR = 'https://npmmirror.com/mirrors/electron/'

  $builderCli = Join-Path $frontend 'node_modules\electron-builder\cli.js'
  $viteCli = Join-Path $frontend 'node_modules\vite\bin\vite.js'
  $builderConfigPath = Join-Path $frontend $BuilderConfig
  if (-not (Test-Path $builderConfigPath)) { throw "builder config not found: $builderConfigPath" }
  $buildLog = Join-Path $buildDir 'smoke-builder.log'
  if (-not $Vite) {
    $srcTime = Get-NewestFileTime (Join-Path $frontend 'src')
    $distTime = Get-NewestFileTime (Join-Path $frontend 'dist')
    if ($srcTime -gt $distTime) {
      Warn ('frontend src is newer than dist; enabling -Vite automatically (src={0:yyyy-MM-dd HH:mm:ss}, dist={1:yyyy-MM-dd HH:mm:ss})' -f $srcTime, $distTime)
      $Vite = $true
    }
  }
  Push-Location $frontend
  try {
    if ($Vite) {
      Step 'Running vite build'
      & node $viteCli build 2>&1 | Tee-Object -FilePath $buildLog | Select-Object -Last 5
      if ($LASTEXITCODE -ne 0) { throw "vite build failed with exit code $LASTEXITCODE" }
      Ok 'vite build'
    }

    $attempt = 1
    while ($true) {
      & node $builderCli --config $BuilderConfig --win 2>&1 |
        Tee-Object -FilePath $buildLog -Append | Select-Object -Last 6
      $code = $LASTEXITCODE
      if ($code -eq 0) { break }
      $logText = ''
      try { $logText = Get-Content $buildLog -Raw -ErrorAction SilentlyContinue } catch {}
      if ($attempt -eq 1 -and $logText -match 'ENOENT') {
        Warn "electron-builder transient ENOENT, retrying once"
        $attempt++
        continue
      }
      throw "electron-builder failed with exit code $code (log: $buildLog)"
    }
  }
  finally { Pop-Location }

  Ok 'electron-builder exit 0'
  $wdResource = Join-Path $OutDir 'resources\watchdog.cjs'
  if (-not (Test-Path $wdResource)) { throw "missing $wdResource" }
  Ok 'resources/watchdog.cjs present'
}

function Find-AppExe {
  $exe = Get-ChildItem $OutDir -Filter '*.exe' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1
  if (-not $exe) { throw "app exe not found in $OutDir" }
  return $exe.FullName
}

function Start-Detached([string]$exe) {
  Step 'Starting app via WMI (outside terminal Job Object)'
  $commandLine = '"' + $exe + '"'
  if ($DebugPort -gt 0) { $commandLine += " --remote-debugging-port=$DebugPort" }
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = $commandLine
    CurrentDirectory = $OutDir
  }
  if ($r.ReturnValue -ne 0) { throw "WMI Create failed ReturnValue=$($r.ReturnValue)" }
  Ok "launched PID=$($r.ProcessId)"
  return $r.ProcessId
}

function Get-WatchdogProcessCount {
  # Match by executable path, not Chinese product name; PowerShell/TRAE command
  # lines also contain the literal "watchdog.cjs" and must not be counted.
  $rootEsc2 = [regex]::Escape($ProjectRoot)
  $all = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and ($_.CommandLine -match 'watchdog\.cjs') -and
    (
      ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($OutDir, [StringComparison]::OrdinalIgnoreCase)) -or
      ($_.Name -in @('electron.exe', 'node.exe') -and $_.CommandLine -match $rootEsc2)
    )
  }
  return @($all).Count
}

function Wait-HttpOk([int]$Seconds) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/api/llm/status" -TimeoutSec 8
      if ($resp.StatusCode -eq 200) { return $true }
    } catch {}
    Start-Sleep -Seconds 2
  }
  return $false
}

function Invoke-Smoke([int]$LaunchedPid, [string]$ExpectedExe) {
  Step 'Verifying backend, state and watchdog'
  if (-not (Wait-PortUp 100)) { throw "backend did not listen on $Port" }
  Ok "port $Port listening"
  if (-not (Wait-HttpOk 40)) { throw '/api/llm/status did not return 200' }
  Ok 'backend /api/llm/status 200'

  $wd = Find-WatchdogState
  if (-not $wd) { throw 'watchdog state.json not found' }
  $st = Read-State $wd
  if (-not $st.appExe -or ([string]$st.appExe).ToLowerInvariant() -ne $ExpectedExe.ToLowerInvariant()) {
    throw "state belongs to another instance: appExe=$($st.appExe); expected=$ExpectedExe. Kill dev/other instances and retry."
  }
  Ok "state appExe matches packaged exe"
  if (-not (Test-PidAlive $st.parentPid)) { throw "state parentPid $($st.parentPid) is not alive" }
  Ok "main alive parentPid=$($st.parentPid) backendPid=$($st.backendPid)"

  $wdCount = 0
  $deadline = (Get-Date).AddSeconds(20)
  while ((Get-Date) -lt $deadline) {
    $wdCount = Get-WatchdogProcessCount
    if ($wdCount -ge 1) { break }
    Start-Sleep -Seconds 2
  }
  if ($wdCount -lt 1) { throw 'watchdog process not found' }
  Ok "watchdog process count=$wdCount"
  return $wd
}

function Invoke-CrashRecovery($wd) {
  Step 'Crash test: killing main process without normal-stop flag'
  $before = Read-State $wd
  $oldPid = $before.parentPid
  try { Stop-Process -Id ([int]$oldPid) -Force -ErrorAction Stop } catch { throw "failed to kill main $oldPid" }

  $deadline = (Get-Date).AddSeconds(80)
  $restarted = $false
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 3
    $st = Read-State $wd
    if ($st -and $st.parentPid -ne $oldPid -and (Test-PidAlive $st.parentPid) -and (Test-PortUp)) {
      $restarted = $true
      break
    }
  }
  if (-not $restarted) {
    $tail = @()
    if (Test-Path $crashLog) { $tail = Get-Content $crashLog -Tail 12 | Where-Object { $_ -match 'watchdog' } }
    throw "watchdog did not restart app; recent watchdog log: $($tail -join ' || ')"
  }
  Start-Sleep -Seconds 8
  if (-not (Wait-HttpOk 40)) { throw 'restarted backend /api/llm/status not 200' }
  $wdCount = Get-WatchdogProcessCount
  if ($wdCount -lt 1) { throw 'new watchdog not running after restart' }
  $flag = Join-Path $wd.Dir 'normal-stop.flag'
  if (Test-Path $flag) { Warn 'normal-stop.flag still exists after restart; new instance should have cleared it' }
  Ok "crash recovery: $oldPid -> $($st.parentPid), backend 200, watchdog=$wdCount"
}

# ---------------- main ----------------
if (-not (Test-Path (Join-Path $frontend 'electron\main.cjs'))) {
  throw "ProjectRoot invalid: $ProjectRoot (frontend/electron/main.cjs missing)"
}

if ($VerifyOnly) {
  Assert-RunningInstanceMatchesOutDir
  Invoke-FrontendArtifactCheck $false
  Write-Host ''
  Write-Host 'ARTIFACT_VERIFY_RESULT=PASS' -ForegroundColor Green
  $global:LASTEXITCODE = 0
  exit 0
}

$crashBefore = 0
if (Test-Path $crashLog) {
  $crashBefore = @(Select-String -Path $crashLog -Pattern 'render-process-gone' -ErrorAction SilentlyContinue).Count
}

Stop-ShengXing
if ($Build) {
  Clear-OutDir
  Invoke-Builder
  Invoke-FrontendArtifactCheck $true
} else {
  # Restart-only smoke tests must still prove that the installed asar contains
  # the expected fixes; freshness is only enforced for a fresh build.
  Invoke-FrontendArtifactCheck $false
}

$exe = Find-AppExe
$launched = Start-Detached $exe
$wd = Invoke-Smoke $launched $exe

if ($DebugPort -gt 0 -and -not $SkipFrontendCheck) {
  Step 'Verifying live renderer layout and chat position'
  $verifier = Join-Path $SkillScriptsDir 'verify-frontend-artifacts.cjs'
  $nodeExe = 'node'
  if (Test-Path 'D:\libretv\node\node.exe') { $nodeExe = 'D:\libretv\node\node.exe' }
  & $nodeExe $verifier --cdp-port $DebugPort --require-chat-bottom --expect-asar (Join-Path $OutDir 'resources\app.asar')
  if ($LASTEXITCODE -ne 0) { throw 'live renderer verification failed (see FAIL lines above)' }
  Ok 'live renderer checks passed'
}

if ($CrashTest) { Invoke-CrashRecovery $wd }

$crashAfter = 0
if (Test-Path $crashLog) {
  $crashAfter = @(Select-String -Path $crashLog -Pattern 'render-process-gone' -ErrorAction SilentlyContinue).Count
}
if ($crashAfter -gt $crashBefore) {
  Warn "render-process-gone count increased by $($crashAfter - $crashBefore); inspect $crashLog"
} else {
  Ok 'no new render-process-gone during smoke test'
}

Write-Host ''
Write-Host 'SMOKE_RESULT=PASS' -ForegroundColor Green
# Native commands (taskkill/robocopy) leave a stale LASTEXITCODE; report explicit success.
$global:LASTEXITCODE = 0

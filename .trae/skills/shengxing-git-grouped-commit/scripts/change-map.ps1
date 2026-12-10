param(
    [string]$Repo = "D:\timeplay\TimePlay",
    [switch]$Remote,
    [int]$RecentSeconds = 300
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$env:GIT_PAGER = 'cat'

if (-not (Test-Path -LiteralPath $Repo)) {
    Write-Output "[ERROR] repo not found: $Repo"
    exit 2
}

Write-Output "=== CHANGE MAP ==="
Write-Output ("repo: " + $Repo)
Write-Output ("time: " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))

# Resolve the executable once by full path. Do NOT name the wrapper 'git'/'Git' --
# PowerShell command lookup is case-insensitive, so '& git' inside a function named
# 'Git' recurses into itself (CallDepthOverflow). 'git.exe' full path avoids any
# alias/function shadowing.
$gitCmd = (Get-Command git.exe -ErrorAction SilentlyContinue).Source
if (-not $gitCmd) { $gitCmd = (Get-Command git -ErrorAction SilentlyContinue).Source }
if (-not $gitCmd) { Write-Output "[ERROR] git.exe not found in PATH"; exit 2 }
function RunGit { & $gitCmd -C $Repo @args }

# HEAD / local refs
$head = (RunGit rev-parse --short HEAD).Trim()
$originMaster = $null
try { $originMaster = (RunGit rev-parse --short origin/master).Trim() } catch { $originMaster = '<unavailable>' }
Write-Output ("HEAD           : " + $head)
Write-Output ("origin/master  : " + $originMaster + "  (local tracking ref; use -Remote for live check)")

$unpushed = @(RunGit log --oneline origin/master..HEAD)
Write-Output ("unpushed commits: " + $unpushed.Count)
if ($unpushed.Count -gt 0) { $unpushed | ForEach-Object { Write-Output ("  " + $_) } }

# index lock
$lock = Join-Path $Repo '.git\index.lock'
Write-Output ("index.lock     : " + (Test-Path -LiteralPath $lock))

# concurrent build / git processes
Write-Output "--- active node/git processes ---"
$procs = @()
try {
    $procs = Get-CimInstance Win32_Process -Filter "Name='node.exe' OR Name='git.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and ($_.CommandLine -match 'vite|electron-builder|git ' -or $_.CommandLine -match [regex]::Escape($Repo)) }
} catch {}
if ($procs.Count -gt 0) {
    $procs | ForEach-Object {
        $c = if ($_.CommandLine) { $_.CommandLine.Substring(0, [Math]::Min(150, $_.CommandLine.Length)) } else { '' }
        Write-Output ("  pid=" + $_.ProcessId + "  " + $c)
    }
} else { Write-Output "  (none)" }

# live remote check
if ($Remote) {
    Write-Output "--- ls-remote origin master ---"
    RunGit ls-remote origin master
    Write-Output ("ls-remote exit: " + $LASTEXITCODE)
}

# status (Chinese paths readable)
Write-Output "--- status ---"
RunGit -c core.quotepath=false status --porcelain=v1 -uall

# diffstat
Write-Output "--- diffstat (tracked) ---"
RunGit -c core.quotepath=false diff --stat

# mtimes of changed files: detect in-flight writes
Write-Output "--- mtimes (recent writes last $RecentSeconds s flagged) ---"
$cut = (Get-Date).AddSeconds(-$RecentSeconds)
$statusLines = @(RunGit -c core.quotepath=false status --porcelain=v1 -uall)
foreach ($line in $statusLines) {
    if ($line.Length -lt 4) { continue }
    $p = $line.Substring(3).Trim()
    if ($p.StartsWith('"')) { $p = $p.Trim('"') }
    $full = Join-Path $Repo $p
    if (Test-Path -LiteralPath $full) {
        $i = Get-Item -LiteralPath $full
        $flag = if ($i.LastWriteTime -gt $cut) { '  <-- RECENT' } else { '' }
        Write-Output ("  " + $i.LastWriteTime.ToString('HH:mm:ss') + "  " + ('{0,8}' -f $i.Length) + "  " + $p + $flag)
    } else {
        Write-Output ("  (missing on disk) " + $p)
    }
}

# training log activity (signals eval still running)
Write-Output "--- training/log activity (last 10 min) ---"
$logCut = (Get-Date).AddMinutes(-10)
$logs = @(Get-ChildItem -LiteralPath (Join-Path $Repo 'calendar_backend\training') -ErrorAction SilentlyContinue -File |
    Where-Object { $_.Extension -in '.log','.txt' -and $_.LastWriteTime -gt $logCut })
if ($logs.Count -gt 0) {
    $logs | Sort-Object LastWriteTime -Descending | Select-Object -First 8 |
        ForEach-Object { Write-Output ("  " + $_.LastWriteTime.ToString('HH:mm:ss') + "  " + $_.Name) }
} else { Write-Output "  (none)" }

Write-Output "=== END ==="
exit 0

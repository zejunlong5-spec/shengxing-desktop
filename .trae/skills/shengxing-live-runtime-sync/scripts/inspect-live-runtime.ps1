[CmdletBinding()]
param(
    [string]$ProjectRoot = 'D:\timeplay\TimePlay',
    [string]$RelativeFile = 'agent\agent.py',
    [string]$MarkerPattern = '_restore_explicit_train_stations'
)

# Keep this file ASCII-only: Windows PowerShell 5 reads BOM-less UTF-8 as ANSI,
# so non-ASCII process-name literals in this script would fail to match.

$ErrorActionPreference = 'Continue'

function Get-CimProc {
    param([int]$ProcId)
    try {
        return Get-CimInstance Win32_Process -Filter "ProcessId=$ProcId" -ErrorAction Stop
    } catch {
        return $null
    }
}

function Get-BackendDirForExe {
    param([string]$ExePath)
    if ([string]::IsNullOrWhiteSpace($ExePath)) { return $null }
    if ($ExePath -match '(?i)\\win-unpacked\\[^\\]+\.exe$') {
        $idx = $ExePath.ToLowerInvariant().IndexOf('\win-unpacked\')
        $root = $ExePath.Substring(0, $idx + '\win-unpacked'.Length)
        return (Join-Path $root 'resources\calendar_backend')
    }
    if ($ExePath -match '(?i)\\frontend\\node_modules\\electron\\dist\\electron\.exe$') {
        return (Join-Path $ProjectRoot 'calendar_backend')
    }
    if ($ExePath -match '(?i)^(.*\\[^\\]+-source)\\frontend\\node_modules\\electron\\') {
        return (Join-Path $Matches[1] 'calendar_backend')
    }
    return $null
}

function Get-MarkerCount {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return 'MISSING' }
    try {
        return @(Select-String -LiteralPath $Path -Pattern $MarkerPattern -SimpleMatch -ErrorAction Stop).Count
    } catch {
        return 'READ_ERROR'
    }
}

function Show-BackendMarker {
    param([string]$BackendDir, [string]$Prefix)
    if (-not $BackendDir) {
        Write-Output "$Prefix backend=UNKNOWN (derive from main.cjs PROJECT_ROOT)"
        return
    }
    $target = Join-Path $BackendDir $RelativeFile
    Write-Output "$Prefix backend=$BackendDir"
    Write-Output "$Prefix marker_count=$(Get-MarkerCount $target) file=$target"
}

Write-Output "project_root=$ProjectRoot"
Write-Output "compare_file=$RelativeFile"
Write-Output "marker=$MarkerPattern"
$sourceFile = Join-Path $ProjectRoot "calendar_backend\$RelativeFile"
Write-Output "SOURCE marker_count=$(Get-MarkerCount $sourceFile) path=$sourceFile"

Write-Output ''
Write-Output '=== app executables under TimePlay ==='
$appExes = @{}
try {
    $all = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    foreach ($p in $all) {
        $exe = [string]$p.ExecutablePath
        if ($exe -match '(?i)timeplay' -and $exe -match '(?i)\.exe$') {
            if (-not $appExes.ContainsKey($exe)) { $appExes[$exe] = 0 }
            $appExes[$exe] += 1
        }
        if ([string]$p.CommandLine -match '(?i)watchdog\.cjs') {
            Write-Output "watchdog_pid=$($p.ProcessId) exe=$exe"
        }
    }
} catch {
    Write-Output "CIM query failed, falling back to Get-Process: $($_.Exception.Message)"
    foreach ($p in @(Get-Process -ErrorAction SilentlyContinue)) {
        $exe = [string]$p.Path
        if ($exe -match '(?i)timeplay' -and $exe -match '(?i)\.exe$') {
            if (-not $appExes.ContainsKey($exe)) { $appExes[$exe] = 0 }
            $appExes[$exe] += 1
        }
    }
}
if ($appExes.Count -eq 0) { Write-Output 'none' }
foreach ($exe in $appExes.Keys) {
    # Only root app executables map to a packaged backend; skip python/crashpad here.
    $be = Get-BackendDirForExe $exe
    if ($be -or $exe -match '(?i)electron\.exe$') {
        Write-Output ("app_count={0} exe={1}" -f $appExes[$exe], $exe)
        if ($be) { Show-BackendMarker $be '  ' }
    }
}

Write-Output ''
Write-Output '=== port 8000 listeners ==='
$listenPids = @()
try {
    $listenPids = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction Stop |
        Select-Object -ExpandProperty OwningProcess -Unique)
} catch {
    foreach ($line in @(netstat -ano | Select-String ':8000.*LISTENING')) {
        $procId = ($line.ToString() -replace '.*LISTENING\s+', '').Trim()
        $parsed = 0
        if ([int]::TryParse($procId, [ref]$parsed)) { $listenPids += $parsed }
    }
    $listenPids = @($listenPids | Select-Object -Unique)
}
if ($listenPids.Count -eq 0) { Write-Output '8000 NOT LISTENING' }
foreach ($procId in $listenPids) {
    $cim = Get-CimProc $procId
    $exe = if ($cim) { [string]$cim.ExecutablePath } else { '' }
    $cmd = if ($cim) { [string]$cim.CommandLine } else { '' }
    $parent = if ($cim) { [int]$cim.ParentProcessId } else { 0 }
    Write-Output "listen_pid=$procId parent=$parent"
    Write-Output "  exe=$exe"
    Write-Output "  cmd=$cmd"
    if ($cmd -match '(?i)uvicorn' -and $cmd -match 'main:app') {
        Write-Output '  role=project-backend-candidate (verify DB_PATH/cwd before stopping)'
    } else {
        Write-Output '  role=UNKNOWN-DO-NOT-KILL'
    }

    # Walk up to 5 ancestors so a uv child and .venv launcher resolve to the Electron app.
    $curParent = $parent
    for ($depth = 1; $depth -le 5 -and $curParent -gt 0; $depth++) {
        $anc = Get-CimProc $curParent
        if (-not $anc) { break }
        $ancExe = [string]$anc.ExecutablePath
        $ancCmd = [string]$anc.CommandLine
        Write-Output "  ancestor$depth pid=$curParent exe=$ancExe"
        $be = Get-BackendDirForExe $ancExe
        if ($be) { Show-BackendMarker $be "    " ; break }
        if ($ancCmd -match '(?i)uvicorn' -and $ancCmd -match 'main:app') {
            # The .venv launcher may itself be under resources\calendar_backend.
            if ($ancExe -match '(?i)^(.*\\resources\\calendar_backend)\\') {
                Show-BackendMarker $Matches[1] '    '
                break
            }
        }
        $curParent = [int]$anc.ParentProcessId
    }
}

Write-Output ''
Write-Output 'hint: PID reuse is common; re-run before killing anything. This script is read-only.'
exit 0

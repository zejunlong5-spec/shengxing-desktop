[CmdletBinding()]
param(
    [string]$Root = 'D:\timeplay\TimePlay',
    [switch]$SkipBuild,
    [switch]$NoRestart,
    [int]$TimeoutSeconds = 60
)

$ErrorActionPreference = 'Stop'
$script:BackendWasStopped = $false
$script:WatchdogPids = @()
$script:WatchdogParentPid = $null
$script:WatchdogAppExe = $null

# Chinese product name is built from code points so this .ps1 stays ASCII-safe
# even when Windows PowerShell 5 reads it without a UTF-8 BOM.
$productName = [string]::Concat([char]0x58F0, [char]0x884C)
$watchdogDir = Join-Path (Join-Path $env:APPDATA $productName) 'watchdog'
$watchdogStateFile = Join-Path $watchdogDir 'state.json'
$watchdogStopFile = Join-Path $watchdogDir 'normal-stop.flag'

function Write-Step([string]$Message) {
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Invoke-NativeQuietly {
    # PowerShell 5 turns native stderr output into ErrorRecord objects. Under
    # ErrorActionPreference=Stop, Vite/Python warnings can terminate the script
    # even when the process exits 0. Temporarily use Continue and rely on the
    # real process exit code instead.
    param(
        [Parameter(Mandatory = $true)][scriptblock]$Command,
        [Parameter(Mandatory = $true)][string]$What
    )
    $previous = $ErrorActionPreference
    $global:LASTEXITCODE = $null
    try {
        $ErrorActionPreference = 'Continue'
        & $Command 2>&1 | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { Write-Host $_.Exception.Message }
            else { Write-Host $_ }
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($null -eq $code -or $code -ne 0) {
        throw "$What failed with exit code $code"
    }
}

function Get-BackendListenerPids {
    try {
        return @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique)
    } catch {
        return @()
    }
}

function Read-WatchdogState {
    if (-not (Test-Path $watchdogStateFile)) { return $null }
    try { return Get-Content $watchdogStateFile -Raw -Encoding UTF8 | ConvertFrom-Json }
    catch { return $null }
}

function Disable-WatchdogRestart {
    # Must happen BEFORE killing the parent, otherwise the watchdog may restart
    # the packaged app while files/ports are being cleaned for a dev restart.
    $st = Read-WatchdogState
    if ($st) {
        $script:WatchdogParentPid = $st.parentPid
        $script:WatchdogAppExe = [string]$st.appExe
        if ($st.stopFile) { $script:WatchdogStopFile = [string]$st.stopFile }
    }
    try {
        $stopPath = if ($script:WatchdogStopFile) { $script:WatchdogStopFile } else { $watchdogStopFile }
        New-Item -ItemType Directory -Force -Path (Split-Path $stopPath -Parent) | Out-Null
        Set-Content -Path $stopPath -Value ([string](Get-Date).Ticks) -Encoding ASCII
        Write-Step 'Wrote normal-stop flag to prevent watchdog restart'
    } catch {
        Write-Warning "Could not write watchdog normal-stop flag: $($_.Exception.Message)"
    }

    $rootEsc = [regex]::Escape($Root)
    $script:WatchdogPids = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine -match 'watchdog\.cjs' -and
        ($_.CommandLine -match $rootEsc -or ($script:WatchdogAppExe -and $_.ExecutablePath -eq $script:WatchdogAppExe))
    } | Select-Object -ExpandProperty ProcessId)
}

function Stop-WatchdogProcesses {
    foreach ($wdPid in $script:WatchdogPids) {
        if (-not $wdPid) { continue }
        try {
            Write-Step "Stopping old watchdog PID $wdPid"
            & taskkill.exe /PID ([int]$wdPid) /T /F 2>&1 | Out-Null
        } catch { }
    }
}

function Stop-ProjectElectron {
    $electronExe = Join-Path $Root 'frontend\node_modules\electron\dist\electron.exe'

    # The last app may be the packaged 声行.exe rather than node_modules electron.
    # Use watchdog state only after verifying the PID still belongs to its appExe.
    if ($script:WatchdogParentPid -and $script:WatchdogAppExe) {
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$script:WatchdogParentPid)" -ErrorAction SilentlyContinue
        if ($parent -and $parent.ExecutablePath -and
            ([string]::Equals($parent.ExecutablePath, $script:WatchdogAppExe, [StringComparison]::OrdinalIgnoreCase))) {
            Write-Step "Stopping previous app main PID $($parent.ProcessId)"
            & taskkill.exe /PID ([int]$parent.ProcessId) /T /F 2>&1 | Out-Null
        }
    }

    $targets = @(Get-Process electron -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and ([System.IO.Path]::GetFullPath($_.Path) -eq $electronExe) } catch { $false }
    })
    if ($targets.Count -gt 0) {
        Write-Step "Stopping $($targets.Count) project Electron process(es)"
        $targets | Stop-Process -Force -ErrorAction SilentlyContinue
    }
}

function Stop-ProjectBackend {
    $listenerPids = Get-BackendListenerPids
    foreach ($procId in $listenerPids) {
        if (-not $procId -or $procId -eq 0) { continue }
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
        $cmd = [string]$proc.CommandLine
        # Never kill an unrelated service that happens to use port 8000.
        if ($cmd -match 'uvicorn' -and $cmd -match 'main:app') {
            Write-Step "Stopping project backend PID $procId"
            try {
                & taskkill.exe /PID $procId /T /F 2>&1 | Out-Null
            } catch {
                Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            }
            $script:BackendWasStopped = $true
        } else {
            throw "Port 8000 is occupied by an unrelated process PID $procId. Stop it manually before restarting."
        }
    }
}

try {
    $Root = [System.IO.Path]::GetFullPath($Root)
    $frontend = Join-Path $Root 'frontend'
    $backend = Join-Path $Root 'calendar_backend'
    $electronExe = Join-Path $frontend 'node_modules\electron\dist\electron.exe'
    $python = Join-Path $backend '.venv\Scripts\python.exe'

    if (-not (Test-Path (Join-Path $frontend 'package.json'))) {
        throw "Invalid project root, frontend/package.json not found: $Root"
    }
    if (-not (Test-Path $electronExe)) {
        throw "Electron executable not found: $electronExe. Run npm install first."
    }

    if (-not $SkipBuild) {
        $nodeDir = 'D:\libretv\node'
        if (Test-Path $nodeDir) { $env:Path = "$nodeDir;$env:Path" }

        if (Test-Path $python) {
            Write-Step 'Checking backend Python syntax (excluding .venv)'
            Push-Location $backend
            try {
                Invoke-NativeQuietly -What 'Python compileall' -Command {
                    & $python -m compileall -q -x '[\\/]\.venv' .
                }
            } finally {
                Pop-Location
            }
        } else {
            Write-Warning "Project Python not found, skipped syntax check: $python"
        }

        Write-Step 'Building frontend with Vite'
        Push-Location $frontend
        try {
            Invoke-NativeQuietly -What 'Frontend build' -Command {
                & npm.cmd run build
            }
        } finally {
            Pop-Location
        }
    } else {
        Write-Step 'SkipBuild set; skipped Python check and Vite build'
    }

    if ($NoRestart) {
        Write-Step 'NoRestart set; build/check completed without stopping or starting the app'
        exit 0
    }

    Disable-WatchdogRestart
    Stop-ProjectElectron
    Stop-ProjectBackend
    Stop-WatchdogProcesses
    Start-Sleep -Seconds 2

    $remaining = Get-BackendListenerPids
    if ($remaining.Count -gt 0) {
        Start-Sleep -Seconds 3
        $remaining = Get-BackendListenerPids
    }
    if ($remaining.Count -gt 0) {
        throw "Port 8000 is still listening after stopping the old backend: $($remaining -join ', ')"
    }

    Write-Step 'Starting Electron detached from the TRAE terminal via WMI'
    $cmdLine = "`"$electronExe`" ."
    $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $cmdLine
        CurrentDirectory = $frontend
    }
    if ($created.ReturnValue -ne 0) {
        throw "WMI process creation failed with ReturnValue=$($created.ReturnValue)"
    }
    Write-Host "Launcher PID: $($created.ProcessId)"

    # Chinese product name was initialized near the top of the script.
    $mainTitle = $productName
    $petTitle = [string][char]0x5C0F + [string][char]0x4F34
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $mainPid = $null
    $apiReady = $false

    Write-Step "Waiting up to $TimeoutSeconds seconds for window and backend"
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
        if (-not $mainPid) {
            $win = Get-Process -ErrorAction SilentlyContinue | Where-Object {
                $_.MainWindowTitle.StartsWith($mainTitle) -or $_.MainWindowTitle.StartsWith($petTitle)
            } | Select-Object -First 1
            if ($win) { $mainPid = $win.Id }
        }
        if (-not $apiReady) {
            try {
                $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/agent/sessions' `
                    -UseBasicParsing -TimeoutSec 3
                if ($resp.StatusCode -eq 200) { $apiReady = $true }
            } catch { }
        }
        if ($mainPid -and $apiReady) { break }
    }

    $electronCount = @(Get-Process electron -ErrorAction SilentlyContinue).Count
    $listenCount = @(Get-BackendListenerPids).Count
    Write-Host "window_pid=$mainPid"
    Write-Host "electron_count=$electronCount"
    Write-Host "listen8000=$listenCount"
    Write-Host "api_ready=$apiReady"

    if (-not $mainPid -or -not $apiReady) {
        $backendLog = Join-Path (Join-Path $env:APPDATA $productName) 'backend.log'
        if (Test-Path $backendLog) {
            Write-Warning "Backend log tail: $backendLog"
            Get-Content $backendLog -Tail 30 | ForEach-Object { Write-Host $_ }
        }
        throw "App did not become ready within $TimeoutSeconds seconds (window=$mainPid, api=$apiReady)"
    }

    Write-Step 'Development app is ready'
    exit 0
} catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

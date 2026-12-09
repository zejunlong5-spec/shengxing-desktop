﻿<#
  语音日历 · 桌面应用启动器
  双击桌面快捷方式即：启动后端 + 前端，用独立窗口打开，关闭窗口自动停服。
#>
$ErrorActionPreference = 'Stop'

# 以脚本所在目录为项目根（脚本放在 TimePlay 根目录下）
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir  = Join-Path $ProjectRoot 'calendar_backend'
$FrontendDir = Join-Path $ProjectRoot 'frontend'
$VenvPy      = Join-Path $BackendDir '.venv\Scripts\python.exe'
$ViteEntry   = Join-Path $FrontendDir 'node_modules\vite\bin\vite.js'
$Url         = 'http://127.0.0.1:5173/'
$ProfileDir  = Join-Path $env:LOCALAPPDATA 'VoiceCalendarApp\edge-profile'

function Test-Port($port) {
    try {
        return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1)
    } catch { return $false }
}

function Wait-Url($url, $timeoutSec = 45) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 3 -ErrorAction Stop
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 600
    }
    return $false
}

$started = New-Object System.Collections.Generic.List[int]
function Stop-Started {
    foreach ($procId in $started) {
        try { taskkill /PID $procId /T /F 2>$null | Out-Null } catch { }
    }
}

try {
    # 解析 Node.js
    $node = $null
    try { $node = (Get-Command node -ErrorAction Stop).Source } catch { }
    if (-not $node) {
        $cand = Get-ChildItem (Join-Path $env:USERPROFILE '.workbuddy\binaries\node\versions') `
            -Recurse -Filter node.exe -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cand) { $node = $cand.FullName }
    }
    if (-not $node -or -not (Test-Path $node)) { throw '未找到 Node.js，请先安装或将 node.exe 加入 PATH。' }
    if (-not (Test-Path $VenvPy)) { throw "未找到后端虚拟环境：`r`n$VenvPy`r`n请先运行环境配置。" }
    if (-not (Test-Path $ViteEntry)) { throw "未找到前端依赖（vite），请先在 frontend 目录执行 npm install。" }

    # 解析 Edge / Chrome（优先 Edge）
    $browser = @(
        'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        'C:\Program Files\Google\Chrome\Application\chrome.exe',
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $browser) {
        $b = Get-Command msedge -ErrorAction SilentlyContinue
        if ($b) { $browser = $b.Source }
    }
    if (-not $browser) { throw '未找到 Edge 或 Chrome，无法打开应用窗口。' }

    # 启动后端（端口空闲时才启，避免重复启动）
    if (-not (Test-Port 8000)) {
        $p = Start-Process -FilePath $VenvPy `
            -ArgumentList @('-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000') `
            -WorkingDirectory $BackendDir -WindowStyle Hidden -PassThru
        $started.Add($p.Id)
    }
    # 启动前端
    if (-not (Test-Port 5173)) {
        $p = Start-Process -FilePath $node `
            -ArgumentList @($ViteEntry, '--host', '127.0.0.1', '--port', '5173') `
            -WorkingDirectory $FrontendDir -WindowStyle Hidden -PassThru
        $started.Add($p.Id)
    }

    # 等待前端就绪
    if (-not (Wait-Url $Url 45)) {
        Stop-Started
        throw '前端服务启动超时（45 秒内无响应），请检查后端/前端日志。'
    }

    New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
    # 用独立 user-data-dir 打开应用窗口，确保进程生命周期与窗口绑定
    $app = Start-Process -FilePath $browser `
        -ArgumentList @("--app=$Url", "--user-data-dir=$ProfileDir") -PassThru
    Wait-Process -Id $app.Id -ErrorAction SilentlyContinue
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, '语音日历 启动失败', 'OK', 'Error') | Out-Null
} finally {
    Stop-Started
}

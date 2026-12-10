# 声行项目一键构建验证：停旧进程 → vite build → electron-builder 打包 → WMI 脱离启动
# 运行：powershell -ExecutionPolicy Bypass -File "D:\timeplay\TimePlay\.trae\skills\shengxing-build-verify\scripts\build-verify.ps1"
# 跑完后请手动：等 10~12 秒查 %APPDATA%\声行\backend.log，再截屏验证界面。
$ErrorActionPreference = 'Stop'

$FRONTEND = 'D:\timeplay\TimePlay\frontend'
$NODE_DIR = 'D:\libretv\node'
$BUILD_DIR = 'D:\timeplay\build\preview'
$EXE = "$BUILD_DIR\win-unpacked\声行.exe"

function Step($n, $msg) { Write-Host ""; Write-Host "==> [$n] $msg" -ForegroundColor Cyan }

Step 1/4 '停止旧进程（声行 / electron / python）'
Get-Process | Where-Object { $_.ProcessName -match '声行|electron|python' } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1
Write-Host '旧进程已清理' -ForegroundColor DarkGray

Step 2/4 '前端 vite build'
$env:PATH = "$NODE_DIR;$env:PATH"
Set-Location $FRONTEND
& npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw "vite build 失败 (exit code $LASTEXITCODE)" }
Write-Host 'build 成功' -ForegroundColor Green

Step 3/4 '清理旧产物 + electron-builder 打包 win 预览版'
# 先删旧产物：electron-builder 自清理 .venv 深层目录时会报 ENOTEMPTY，手动删干净避免打包失败
if (Test-Path $BUILD_DIR) {
  Remove-Item $BUILD_DIR -Recurse -Force -ErrorAction SilentlyContinue
  if (Test-Path $BUILD_DIR) { throw "旧产物清理失败：$BUILD_DIR 可能被占用，请关闭应用后重试" }
  Write-Host '旧产物已清理' -ForegroundColor DarkGray
}
& npx.cmd electron-builder --config electron-builder.preview.yml --win
if ($LASTEXITCODE -ne 0) { throw "electron-builder 打包失败 (exit code $LASTEXITCODE)" }
Write-Host '打包成功' -ForegroundColor Green

Step 4/4 'WMI 脱离启动（避免被终端清理子进程）'
if (-not (Test-Path $EXE)) { throw "找不到 exe: $EXE" }
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = "`"$EXE`""
  CurrentDirectory = (Split-Path $EXE)
}
Write-Host "启动完成 PID=$($r.ProcessId) ReturnValue=$($r.ReturnValue)" -ForegroundColor Green

Write-Host ""
Write-Host '全部完成。下一步手动验证：' -ForegroundColor Yellow
Write-Host '  1. 等 10~12 秒，查 %APPDATA%\声行\backend.log 确认后端启动'
Write-Host '  2. 截屏（先 SetProcessDPIAware）确认桌宠/界面正常'

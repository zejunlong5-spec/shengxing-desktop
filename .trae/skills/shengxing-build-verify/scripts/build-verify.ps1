# 声行项目一键构建验证：停旧进程 → vite build → electron-builder 打包 → WMI 脱离启动
# 运行：powershell -ExecutionPolicy Bypass -File "D:\timeplay\TimePlay\.trae\skills\shengxing-build-verify\scripts\build-verify.ps1"
# 跑完后请手动：等 10~12 秒查 %APPDATA%\声行\backend.log，再截屏验证界面。
$ErrorActionPreference = 'Stop'

$FRONTEND = 'D:\timeplay\TimePlay\frontend'
$NODE_DIR = 'D:\libretv\node'
$BUILD_DIR = 'D:\timeplay\build\preview'
$EXE = "$BUILD_DIR\win-unpacked\声行.exe"

function Step($n, $msg) { Write-Host ""; Write-Host "==> [$n] $msg" -ForegroundColor Cyan }

Step 1/4 '停止旧进程（声行 / electron / 后端，不碰训练 python）'
# 说明：
#  - 只清理 electron/声行 与 端口 8000 上的 uvicorn main:app；绝不误杀 v12 训练等其它 python。
#  - 后端用 taskkill /T /F（退出码=1），与真实崩溃的 0xFFFFFFFF 可区分，便于排查；
#    之前用 Stop-Process -Force 会产生 0xFFFFFFFF，和原生崩溃在 backend.log 里无法区分。
$killed = @()
Get-Process | Where-Object { $_.ProcessName -match '声行|electron' } | ForEach-Object {
  try { Stop-Process -Id $_.Id -Force -ErrorAction Stop; $killed += "$($_.ProcessName)($($_.Id))" } catch {}
}
$listenerPids = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
  Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($bp in $listenerPids) {
  if (-not $bp -or $bp -eq 0) { continue }
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $bp" -ErrorAction SilentlyContinue
  if ($proc -and $proc.CommandLine -match 'uvicorn' -and $proc.CommandLine -match 'main:app') {
    & taskkill.exe /PID $bp /T /F 2>&1 | Out-Null
    $killed += "backend($bp)"
  }
}
Start-Sleep -Seconds 1
Write-Host ("已清理: " + ($(if ($killed.Count) { $killed -join ', ' } else { '无' }))) -ForegroundColor DarkGray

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

# 包内产物门禁：防止 src 已修复但 dist 陈旧，或 asar 中新旧 hash 文件混用。
$frontendVerifier = 'E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-build-verify\scripts\verify-frontend-artifacts.cjs'
$asarModule = Join-Path $FRONTEND 'node_modules\@electron\asar'
& node $frontendVerifier `
  --asar (Join-Path $BUILD_DIR 'win-unpacked\resources\app.asar') `
  --source-frontend $FRONTEND `
  --require-fresh-dist `
  --asar-module $asarModule
if ($LASTEXITCODE -ne 0) { throw 'app.asar 前端产物验证失败，停止发布；请先重新执行 vite build' }
Write-Host 'app.asar 产物与关键修复验证通过' -ForegroundColor Green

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

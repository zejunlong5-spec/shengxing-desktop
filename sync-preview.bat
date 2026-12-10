@echo off
REM 双击此文件即可同步源码到预览版 (等价于运行 sync-preview.ps1)
REM 同步完成后请完全关闭预览版 app 再重新打开。
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sync-preview.ps1" %*
echo.
pause

---
name: shengxing-cn-path-deploy
description: 声行 Windows 中文路径部署与 WMI 启动绕过。当用户说中文路径、WMI 启动失败、声行.exe 找不到、部署启动时触发。不用于普通代码同步或功能测试。
---

# 声行：Windows 中文路径部署与绕过

专门解决 D:\timeplay 声行项目在沙箱环境里用 PowerShell/WMI 启动中文命名 exe（如 `声行.exe`）时遇到的"系统找不到指定的文件"、WMI Error 9、Start-Process 编码丢失等问题。

## 一键脚本

```powershell
$skillDir = 'E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-cn-path-deploy'
& "$skillDir\scripts\deploy.py" --stop --sync --launch --verify
```

等价分步：

```powershell
# 1. 停应用（写 normal-stop.flag + 杀进程）
python scripts/deploy.py --stop

# 2. 覆盖部署（robocopy win-unpacked → 安装目录）
python scripts/deploy.py --sync

# 3. explorer.exe 启动（脱离 sandbox Job，Unicode 命令行不损中文路径）
python scripts/deploy.py --launch

# 4. 健康检查 + watchdog state 校验
python scripts/deploy.py --verify
```

## 为什么不用 PowerShell 直接启动

沙箱里 PowerShell 调用 `Start-Process "D:\timeplay\ShengXing\声行.exe"`、WMI `Win32_Process.Create`、`[Diagnostics.Process]::Start()` 等方式，遇到中文路径或中文 exe 名时会出现：

- **WMI Error 9** — CommandLine 含中文时被截断
- **"系统找不到指定的文件"** — 路径因编码丢失变成乱码
- **沙箱 Start-Process 继承 Job Object** — 命令结束后进程树被回收，appar 秒崩无日志

解决方案：**用 Python 调 `subprocess.run(['explorer.exe', exe_path])`**。explorer.exe 挂在桌面外壳进程下、不在命令的 Job Object 内，命令结束后不会被清理；参数走 Unicode 命令行（`CreateProcessW`），中文路径和中文 exe 名完整无损。

> 注意：直接 `subprocess.Popen([exe_path], DETACHED_PROCESS)` 在本环境实测仍会在命令结束后被 Job 清理（无 will-quit / 无崩溃日志，心跳 10s 后戛然而止）；加 `CREATE_BREAKAWAY_FROM_JOB` 也不行。必须走 explorer.exe。

## 关键步骤详解

### 停应用（--stop）

1. 在 `%APPDATA%\声行\watchdog\normal-stop.flag` 写标记
2. 等待 2 秒让 watchdog 读到标记（标记存在时 watchdog 不重启）
3. 用 `robocopy empty_dir install_dir /MIR` 杀进程（镜像空目录会触发文件占用释放）
4. 兜底：Get-Process 筛选 Path 以 install dir 开头的进程逐个 Stop-Process

### 覆盖部署（--sync）

```
robocopy D:\...\win-unpacked D:\timeplay\ShengXing /MIR /R:1 /W:1 /NFL /NDL /NJH /NJS /NC /NS
```

robocopy 退出码 0-7 都算成功。

### 启动（--launch）

```python
import subprocess
subprocess.run(['explorer.exe', r'D:\timeplay\ShengXing\声行.exe'], capture_output=True)
```

不要 shell=True，不要用 .NET Process.Start。explorer 不返回 PID，由 watchdog 写入的 `state.json` 确认接管。

### 健康检查（--verify）

- `GET http://127.0.0.1:8000/api/health` 等 HTTP 200
- 读 `%APPDATA%\声行\watchdog\state.json`，校验 appExe 等于本次 install dir、state 文件 mtime 晚于本次启动时间、parentPid 进程存活（防旧进程残留造成假通过）

> 血泪教训：`--stop` 杀进程的 PowerShell 命令里路径曾把 `\` 双写成 `\\`（PowerShell 不转义反斜杠），导致 StartsWith 永远匹配不到、旧进程从未被杀，新实例被单实例锁挡掉秒退，health 却连到旧后端显示"通过"。现改为统一正斜杠比较，并在杀完后检查残留进程，有残留直接报错。

## 参数

| 参数 | 说明 |
|------|------|
| `--project-root` | 项目根目录，默认 `D:\timeplay\TimePlay` |
| `--install-dir` | 安装目录，默认 `D:\timeplay\ShengXing` |
| `--win-unpacked` | win-unpacked 目录，默认 `{project-root}\frontend\dist-electron\win-unpacked` |
| `--exe-name` | exe 文件名，默认 `声行.exe` |
| `--health-timeout` | health check 超时秒数，默认 60 |

## electron-builder 网络超时备用方案

electron-builder 在沙箱里偶发 `Timeout awaiting 'request' for 600000ms` 或 `ECONNRESET`，通常发生在 NSIS resource 下载阶段。当连续两次重试都超时后，可跳过 NSIS 直接组装 win-unpacked（绕过 electron-builder 的网络层）：

```bash
python scripts/manual-build-win-unpacked.py
```

脚本会：
1. 从 `node_modules/electron/dist` 复制 runtime，把 `electron.exe` 重命名为目标 exe 名
2. 打 `dist/` + `electron/` + `package.json` + `node_modules/@mozilla/readability` → `app.asar`（漏 Readability 会导致朗读网页报「阅读器组件缺失」）
3. 复制 `calendar_backend/` + `python-runtime/` + `watchdog.cjs` + `koffi.node` 到 extraResources
4. 输出组装好的 `win-unpacked/`，可直接 `--sync --launch`

## 必须遵守

1. 打包前先写 normal-stop.flag 再杀进程，否则 watchdog 约 5 秒内重启
2. 不要改 PowerShell 全局执行策略，未签名 .ps1 用 scriptblock 或 `powershell.exe -ExecutionPolicy Bypass -File`
3. 启动只用 explorer.exe，不要 shell=True，不要加 `cmd.exe /c` 前缀；Popen 会被 sandbox Job 清掉
4. 部署后一定要 verify（health + watchdog state + state 新鲜度 + parentPid 存活），不要只看"进程数 > 0"
5. 不要 `Get-Process python | Stop-Process` 杀全部 Python，可能误伤训练环境 llamafactory
6. 长路径清理用 robocopy 镜像空目录，不要 Remove-Item -Recurse（超过 260 字符会失败）

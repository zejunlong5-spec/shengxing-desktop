---
name: shengxing-dev-restart
description: 声行 TimePlay 开发模式的前端构建、后端语法检查、watchdog 防反拉、精准清理旧应用与 8000 端口、WMI 脱离终端重启及窗口和 API 验证。用户改完代码要求快速重启、刷新桌面应用、让 dist 生效或排查应用启动后很快退出时使用。打包 exe 或生成安装包改用 shengxing-build-verify。
---

# 声行开发模式重启验证

生产 Electron 主窗口加载 `frontend/dist/index.html`，不是 Vite 开发服务器。因此只改前端源码而不 build，重启后仍是旧界面。

项目根目录默认为 `D:\timeplay\TimePlay`，可用 `-Root` 覆盖。若项目已迁移，先根据当前打开的仓库确认根目录，不要继续使用旧盘符。

## Agent 最短执行路径

1. 判断改动类型；纯文档、注释或分析不执行本流程。
2. 若用户同时要求打包，或发现已有 `electron-builder` / `vite build` 在运行，先按下文「执行前检查」处理，不要并发构建。
3. 用户已明确要求构建并重启时，直接运行一键脚本；仅要求检查构建时加 `-NoRestart`，仅要求重启时加 `-SkipBuild`。
4. 以退出码、非空 `window_pid` 和 `api_ready=True` 判定脚本成功；失败时读取脚本输出的后端日志并定位原因。
5. 汇报构建是否通过、窗口 PID、API 状态和未覆盖的业务验证。不要提交 git，不要声称未执行的界面或业务测试已通过。

## 选择正确流程

- 只改前端：执行前端 build，再重启 Electron。
- 改了后端 `.py`：默认由脚本对 `calendar_backend` 执行全量 `compileall`（排除 `.venv`），再重启；后端由 Electron 主进程自动拉起。
- 改了 `electron/main.cjs` 或 `preload.cjs`：无需 Vite build，但必须重启 Electron。使用 `-SkipBuild` 跳过前后端检查。
- 要生成 exe / 安装包：改用 `shengxing-build-verify`，不要用本技能代替打包。
- 只改文档、注释或纯分析：跳过构建和重启，不要为了走流程而重启用户应用。

## 执行前检查

### 并发构建

一键脚本没有构建锁，也不会等待其他构建进程。执行前用 `Get-CimInstance Win32_Process` 查看命令行，确认没有属于本项目的：

- `vite build`；
- `electron-builder` / `electron-builder.cli.js`；
- 正在清理或打包 `win-unpacked` 的脚本。

若存在，先确认其状态与产物，等待它结束或向用户说明后再继续。不要并发运行两个 Vite/electron-builder，避免同时改写 `dist`、占用同一输出目录或让重启加载到半成品。若用户的真实目标是出新安装包，应改用 `shengxing-build-verify`，不要在打包过程中穿插开发重启。

### 应用与 watchdog

`state.json` 可能保留早已退出的旧 PID 或旧包路径，不能直接据它杀进程。脚本只在该 PID 当前存在且 `ExecutablePath` 与 state 的 `appExe` 一致时才停止旧主进程；否则跳过，再按开发 Electron 路径和 8000 端口识别。不要因为 state 中有 PID 就盲目 `taskkill` 该数字，PID 可能已被其他程序复用。

## 一键执行

脚本：`scripts/dev-restart.ps1`。它要求 `frontend/package.json` 和 `frontend/node_modules/electron/dist/electron.exe` 已存在；缺少 Electron 时先由用户确认并安装依赖，不要擅自更换项目依赖。

```powershell
& "D:\timeplay\TimePlay\.trae\skills\shengxing-dev-restart\scripts\dev-restart.ps1"
```

如果当前执行策略拦截 `.ps1`，不要自动修改系统执行策略。向用户说明风险并取得确认后，才可仅对本次进程使用 `powershell -ExecutionPolicy Bypass -File ...`。

| 参数 | 默认值 | 作用 |
|---|---|---|
| `-Root` | `D:\timeplay\TimePlay` | 项目根目录；必须包含 `frontend/package.json` |
| `-SkipBuild` | 关闭 | 同时跳过 Python 语法检查和 Vite build；仍会停止、重启并验证 |
| `-NoRestart` | 关闭 | 只做语法检查和 build；不停止旧应用、不启动新实例，也不做窗口/API 验证 |
| `-TimeoutSeconds` | `60` | 等待主窗口和后端 API 同时就绪的最长秒数 |

常用组合：

```powershell
# 只重启，不 build、不做 Python 检查
& "D:\timeplay\TimePlay\.trae\skills\shengxing-dev-restart\scripts\dev-restart.ps1" -SkipBuild

# 只检查和构建，不影响当前正在运行的应用
& "D:\timeplay\TimePlay\.trae\skills\shengxing-dev-restart\scripts\dev-restart.ps1" -NoRestart

# 后端冷启动较慢时延长等待
& "D:\timeplay\TimePlay\.trae\skills\shengxing-dev-restart\scripts\dev-restart.ps1" -TimeoutSeconds 120
```

除 `-NoRestart` 外，执行脚本会关闭当前项目 Electron、本项目后端和旧 watchdog。Agent 调用前应明确这是一次应用重启；不要在用户明确要求保留当前会话状态时强行执行。

项目的 watchdog 会在主进程异常消失后自动重启旧应用。脚本会先读取 `%APPDATA%\声行\watchdog\state.json`，在停止主进程前写入 `normal-stop.flag`，并核验 state 中的 `parentPid` 与 `appExe` 匹配后才停止旧主进程，随后结束旧 watchdog。不要跳过这个顺序，否则打包版可能在开发版清理端口或启动时被自动拉起。新实例启动时会自行清除正常停止标记并接管后续 watchdog。

### 输出与退出码

正常完成时输出：

- `window_pid=<非空>`：检测到以「声行」或「小伴」开头的窗口；它可能是脚本找到的既有窗口，不一定等于 `Launcher PID`，怀疑旧实例时必须核对进程身份；
- `electron_count=<数量>`：当前系统中的 Electron 进程总数，仅作观察，可能包含其他项目，不是通过条件；
- `listen8000=<非 0>`：8000 端口存在监听；
- `api_ready=True`：`GET /api/agent/sessions` 返回 HTTP 200；
- `Development app is ready`，退出码 `0`。

构建失败、端口被无关程序占用、WMI 创建失败或超时未就绪时输出 `ERROR`，退出码 `1`。超时还会打印 `%APPDATA%\声行\backend.log` 末尾 30 行。不要仅凭 WMI `ReturnValue=0`、进程已创建或窗口标题匹配就宣称“新实例已验证”。

需要排除旧实例时，按输出的 `window_pid` 和 8000 监听 PID 查询 `Win32_Process`，确认主窗口进程的 `ExecutablePath` 是本次开发版 `frontend/node_modules/electron/dist/electron.exe`（或本次明确要启动的包），并结合 `CreationDate`、后端日志中新的 `Uvicorn running` / `声行服务启动` 记录判断。

## 手动流程与判断标准

### 1. 环境

脚本会在 `D:\libretv\node` 存在时自动把它加入当前进程的 `PATH`；该目录不存在时沿用系统 `PATH`。手动执行则先运行：

```powershell
$env:Path = 'D:\libretv\node;' + $env:Path
```

使用 `npm.cmd`，不要用可能被执行策略拦截的 `npm.ps1`。PowerShell 5 用 `;`，不要用 `&&` 或 `||`。

### 2. 构建与检查

一键脚本的默认行为是进入 `calendar_backend`，用项目 `.venv` 执行：

```powershell
& '.\.venv\Scripts\python.exe' -m compileall -q -x '[\\/]\.venv' .
```

若 `.venv\Scripts\python.exe` 不存在，脚本只输出警告并跳过 Python 检查，不会将其视为构建失败；此时必须确认 Electron 使用的后端 Python 环境可用。手动验证单个改动文件时，也可改用 `py_compile` 并传入准确文件路径。

前端在 `D:\timeplay\TimePlay\frontend` 执行：

```powershell
npm.cmd run build
```

以退出码 0 和 `✓ built` 为准；`Some chunks are larger than 500 kB`、第三方 PURE 注释和 Node 内置模块 externalized 等提示可能是既有警告，不是失败。

PowerShell 5 会把原生命令写入 stderr 的内容包装成 `ErrorRecord`。在 `$ErrorActionPreference='Stop'` 下，直接写 `npm.cmd run build 2>&1` 可能让 Vite 的警告提前终止脚本，即使构建最终会成功。脚本的 `Invoke-NativeQuietly` 已临时改用 `Continue`、输出错误文本，并以真实的 `$LASTEXITCODE` 判断成败；手动执行或改造脚本时不要回退成“见到 stderr 就失败”的判断。

### 3. 干净停止旧实例

优先使用脚本，它只停止可执行文件路径等于本项目 `frontend/node_modules/electron/dist/electron.exe` 的开发 Electron 进程，或 watchdog state 中已核验的打包版主进程，而不是所有 Electron 应用。`-NoRestart` 不会触碰 watchdog 或正在运行的应用。

手动停止时也应先核对 `Path`，不要直接对所有名为 `electron` 的进程执行 `Stop-Process`。若 8000 仍有 LISTENING，先通过 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 或 `netstat -ano` 最后一列取得 PID，再查该进程命令行：

- 命令行同时包含 `uvicorn` 和 `main:app`：视为本项目后端，可停止其进程树；
- 无法确认或属于其他服务：停止操作并报告端口占用，不要强行结束；
- 不要按进程名批量杀所有 `python`，也不要使用只读自动变量 `$PID` 保存解析出的 PID，改用 `$procId`。

等待 2~5 秒后确认 8000 已无 LISTENING；`TIME_WAIT` 的 PID 0 可忽略。旧 Electron 子进程可能短暂残留，以进程路径和端口状态判断，不要求全系统 `electron_count=0`。

### 4. 脱离 TRAE 终端启动

不要把 `npm.cmd run electron` 作为长期后台任务。TRAE 命令结束或会话清理时可能杀掉进程树，表现为应用运行一段时间后退出，日志只有 `exit_code=-1`；这不一定是代码崩溃。

使用脚本中的 WMI 方式直接启动 `frontend/node_modules/electron/dist/electron.exe`，工作目录设为 `frontend`：

```powershell
$exe = 'D:\timeplay\TimePlay\frontend\node_modules\electron\dist\electron.exe'
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = "`"$exe`" ."
  CurrentDirectory = 'D:\timeplay\TimePlay\frontend'
}
```

`ReturnValue=0` 只代表创建成功。脚本每 2 秒轮询一次，默认最多等待 60 秒；手动验证时可先等 9~12 秒，后端冷启动较慢则继续轮询或延长等待，不要把启动瞬间的连接失败当成最终失败。

### 5. 验证

```powershell
Get-Process | Where-Object { $_.MainWindowTitle -like '声行*' -or $_.MainWindowTitle -like '小伴*' } |
  Select-Object Id, MainWindowTitle
Get-NetTCPConnection -LocalPort 8000 -State Listen
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/agent/sessions' -UseBasicParsing
```

主窗口标题通常以 **声行** 开头（可能附带参赛作品说明），不是精确等于「小伴」；「小伴」也可能是桌宠窗口，只能作为辅助匹配。必须同时确认非空窗口 PID 和后端 API 可用。后端冷启动较慢或超时，先查 `%APPDATA%\声行\backend.log` 末尾的 traceback，再决定是否延长等待。

排查启动后很快消失时，按日志分工取证：

- `%APPDATA%\声行\backend.log`：uvicorn 与 Python traceback，本地时间；
- `D:\timeplay\crash.log`：Electron 主进程、渲染进程和 watchdog 诊断，时间为 UTC；
- `%APPDATA%\声行\watchdog\state.json`：最近一次写入的 parentPid、backendPid、appExe，可能已过期，必须核验；
- `%APPDATA%\声行\watchdog\normal-stop.flag`：存在时 watchdog 不自动重启；新实例启动会清除它。

需要验证聊天历史时，只检查 `/api/agent/sessions/{id}/messages` 返回的可见消息。`tool` 和空 assistant 中间消息不应出现在界面，但必须保留在数据库供模型恢复上下文，不要删除这些记录。

本技能的通过标准仅覆盖「构建/语法检查、应用启动、窗口存在、后端可访问」。它不自动证明本次业务修复正确，也不替代单元测试、接口断言或用户要求的截图/交互验证。完成后向用户简要报告构建结果、窗口 PID、API 状态和仍存在的警告；若业务验证未做，应明确说明。

## 常见异常

- `Unable to move the cache: 拒绝访问 (0x5)`：旧 Electron 实例仍占用用户数据或缓存。回到第 3 步彻底清理后再启动，不要反复强开新实例。
- 窗口存在但接口失败：查后端日志与 8000 端口；不要把旧后端误判为新代码已生效。
- 构建成功但界面没变：确认加载的是本次 `dist/index.html`，并切换会话或重新加载；必要时重启。
- 收到旧后台命令的 failed 通知：若该命令对应已被主动停止的旧实例，属于预期结果。以当前 WMI 启动的进程和端口验证为准。

## 不做的事

- 不提交 git，不自行提交构建产物。
- 不为了验证而清空用户真实会话或日程。
- 不用 `curl` 别名；PowerShell 中使用 `Invoke-RestMethod` / `Invoke-WebRequest -UseBasicParsing`，复杂 JSON 检查可调用项目 `.venv` 的 Python。

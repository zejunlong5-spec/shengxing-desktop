---
name: shengxing-dev-restart
description: 声行 TimePlay 开发模式的前端构建、后端语法检查、watchdog 防反拉、Vite 与 ELECTRON_DEV 排障、WMI 脱离终端重启、窗口和 API 验证，以及项2/项3 桌宠自检。用户要求快速重启、让 dist 或 Vite 生效、排查启动即退出、验证 TTS 暂停唤醒或低置信度反问时使用。打包 exe 改用 shengxing-build-verify。
---

# 声行开发模式重启验证

主窗口和桌宠的渲染来源由 `process.env.ELECTRON_DEV` 决定，而不是 `app.isPackaged`：

- 未设 `ELECTRON_DEV`：主窗口加载 `frontend/dist/index.html`，桌宠加载 `frontend/dist/pet.html`。只改前端源码而不 build，重启后仍是旧界面。
- `ELECTRON_DEV=1`：两者都加载 `http://127.0.0.1:5173`，主窗口自动打开 DevTools，桌宠不自动打开；此时改桌宠源码也走 Vite 热更新。

项目根目录默认为 `D:\timeplay\TimePlay`，可用 `-Root` 覆盖。若项目已迁移，先根据当前打开的仓库确认根目录，不要继续使用旧盘符。

## Agent 最短执行路径

1. 判断改动类型；纯文档、注释或分析不执行本流程。
2. 若用户同时要求打包，或发现已有 `electron-builder` / `vite build` 在运行，先按下文「执行前检查」处理，不要并发构建。
3. 用户已明确要求构建并重启时，直接运行一键脚本；仅要求检查构建时加 `-NoRestart`，仅要求重启时加 `-SkipBuild`。
4. 以退出码、非空 `window_pid` 和 `api_ready=True` 判定脚本成功；失败时读取脚本输出的后端日志并定位原因。
5. 用户要求项2/项3 回归或一键自检时，继续执行下文「项2/项3 免麦自检」，不要用窗口和 API 正常代替业务断言。
6. 汇报构建是否通过、窗口 PID、API 状态和未覆盖的业务验证。不要提交 git，不要声称未执行的界面或业务测试已通过。

## 选择正确流程

- 只改前端：默认执行前端 build，再重启 Electron；用户明确要 Vite 热更新时改为启动 5173 并使用 `ELECTRON_DEV=1`。
- 要验证项2/项3：先确保桌宠代码已进入本次加载的 dist 或 Vite，再执行「项2/项3 免麦自检」。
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

### 4. 需要 Vite 热更新时先启动开发服务器

默认重启脚本不启动 Vite，因为未设 `ELECTRON_DEV` 时两个窗口都读 dist。只有用户明确要开发服务器或桌宠热更新时才走本节。

先检查 5173，再用项目 Node 启动 Vite。不要用一次性 `Start-Process` 后让 shell 立即结束；TRAE 可能回收其子进程，表现为刚探测到 HTTP 200，随后 5173 又消失。优先把 Vite 作为可持续的后台任务运行，或用 WMI 脱离启动：

```powershell
$node = (Get-Command node.exe).Source
$viteJs = 'D:\timeplay\TimePlay\frontend\node_modules\vite\bin\vite.js'
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = "`"$node`" `"$viteJs`" --host 127.0.0.1 --port 5173 --strictPort"
  CurrentDirectory = 'D:\timeplay\TimePlay\frontend'
}
```

Vite 6/Node 的默认 `localhost` 可能只监听 IPv6 `[::1]:5173`。此时 `http://localhost:5173` 返回 200，但 Electron 使用的 `http://127.0.0.1:5173` 会 `ECONNREFUSED`。用上面的 `--host 127.0.0.1` 明确绑定，并分别验证：

```powershell
Invoke-WebRequest 'http://127.0.0.1:5173/pet.html' -UseBasicParsing -TimeoutSec 5
```

若已有 Vite 但只监听 `[::1]`，不要重复启动第二个 Vite；先停止确认属于本项目的旧 Vite，再以 `--host 127.0.0.1` 重启。日志出现 `Failed to load URL ... ERR_CONNECTION_REFUSED` 且没有 `pet ready-to-show` / `spotter ready` 时，先查 5173 绑定，不要误判为桌宠业务代码故障。

### 5. 脱离 TRAE 终端启动

不要把 `npm.cmd run electron` 作为长期后台任务。TRAE 命令结束或会话清理时可能杀掉进程树，表现为应用运行一段时间后退出，日志只有 `exit_code=-1`；这不一定是代码崩溃。

使用脚本中的 WMI 方式直接启动 `frontend/node_modules/electron/dist/electron.exe`，工作目录设为 `frontend`：

```powershell
$exe = 'D:\timeplay\TimePlay\frontend\node_modules\electron\dist\electron.exe'
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = "`"$exe`" ."
  CurrentDirectory = 'D:\timeplay\TimePlay\frontend'
}
```

需要 `ELECTRON_DEV=1` 时，WMI 的 `Win32_Process.Create` 不继承当前 PowerShell 的 `$env:`。不要以为在当前 shell 设置变量后 WMI 子进程就能读到。可由用户在自己的持久终端设置，或在用户明确同意后用 `setx` 设置用户级变量并启动新进程；不要静默留下持久环境变量。WMI 中嵌套 PowerShell `-Command` / `-EncodedCommand` 的注入方式在本环境未验证可靠，不要反复尝试。临时验证也可以直接在已有的交互式终端运行：

```powershell
$env:ELECTRON_DEV = '1'
& 'D:\timeplay\TimePlay\frontend\node_modules\electron\dist\electron.exe' .
```

注意：普通 TRAE shell 里的直接运行可能在命令结束后被回收，所以这种方式只适合用户自己的持久终端，不适合作为 Agent 的长期启动手段。若无法可靠注入 `ELECTRON_DEV`，不要反复重启；退回默认 dist 模式，先 `npm.cmd run build` 再用 WMI 启动。

`ReturnValue=0` 只代表创建成功。脚本每 2 秒轮询一次，默认最多等待 60 秒；手动验证时可先等 9~12 秒，后端冷启动较慢则继续轮询或延长等待，不要把启动瞬间的连接失败当成最终失败。

### 6. 验证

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

## 项2/项3 免麦自检

测试 harness 解决的是麦克风难以稳定构造的条件：项3 需要 ASR 置信度低于 `0.5` 才触发反问，项2 需要精确卡在 TTS 播报期间喊唤醒词。它不验证真实麦克风识别率，也不替代 NVDA、快速通道等其他专项测试。

- 项2：`ipcWake` 验证 `petWakePause` / `petWakeResume` 的 IPC 全链路和 `wake.state` 变化；`wakeSpeak` 验证 `speakOut(text, true)` 播报期间出现 pause、结束后出现 resume。
- 项3：`lowConf('明天的日程')` 注入 `{confidence: 0.2}`，真实进入反问流程；`answerConfirm('是')` 注入 `{confidence: 0.95}` 的确认录音；最后等待 `runReply 完成`。
- 「明天的日程」通常走 QuerySchedule 快速通道，不依赖 LLM key。`gotReply` 只证明回复流程完成，不证明日程内容语义正确。

### 1. 准备最新渲染代码

默认 dist 模式先执行 `npm.cmd run build`（或重启脚本默认流程），否则测的是旧 `pet.html`。`ELECTRON_DEV=1` 且 5173 可用时，桌宠才直接使用 Vite 源码。

自检需要桌宠空闲、唤醒已进入 `listening`、麦克风可用、后端可访问。开始前提醒用户不要操作桌宠；自检会实际播报一段 TTS，并可能打开桌宠 DevTools。

### 2. 选择启动方式

**已有同 userData 实例时，不要直接再启动一个带自检变量的实例。** 单实例锁会让第二个实例在写 `main 启动` 前退出。用户同意重启时，先用本技能的 watchdog 防反拉流程停止旧实例；要保留用户当前实例时，使用独立 `--user-data-dir` 启动临时实例：

```powershell
$profile = 'D:\timeplay\tmp_verify\selftest-profile'
New-Item -ItemType Directory -Force -Path $profile | Out-Null
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = 'D:\timeplay\TimePlay\frontend\node_modules\electron\dist\electron.exe'
$psi.Arguments = ". --user-data-dir=`"$profile`""
$psi.WorkingDirectory = 'D:\timeplay\TimePlay\frontend'
$psi.UseShellExecute = $false
$psi.EnvironmentVariables['VOICE_CALENDAR_SELFTEST'] = '1'
$p = [System.Diagnostics.Process]::Start($psi)
```

`ProcessStartInfo.EnvironmentVariables` 能把变量交给直接子进程；WMI `Create` 不继承当前 shell 的 `$env:`。不要用 `setx` 留下持久用户变量，除非用户明确同意。独立 profile 会使用独立单实例锁和 watchdog 状态；若 8000 已有兼容后端，主进程会按既有逻辑复用，不会重复起后端。

该方式启动的是当前命令的直接子进程，命令结束后可能被 TRAE 进程树回收。因此在同一个 PowerShell 调用中完成启动、轮询 crash.log 直到出现 `自检结果`，不要启动后先返回、下一条命令再等待。若需长期保留临时实例，改用可靠的脱离启动方式，但必须先确认环境变量确实进入主进程（日志出现 `self-test: env detected`）。

### 3. 读取结果

桌宠 console 会由主进程转发到 `D:\timeplay\crash.log`（UTC 时间），无需盯着 DevTools。启动前记录日志行数，随后只看新增部分，或取最后一次自检段：

```powershell
Get-Content 'D:\timeplay\crash.log' |
  Select-String 'env detected|run-selftest|\[test\]|自检明细|自检结果' |
  Select-Object -Last 35 | ForEach-Object { $_.Line }
```

正常顺序为：检测到 env → 自检开始 → 项2 暂停/恢复 → 项2 播报 pause/resume → 项3 低置信度反问 → 确认「是」→ `runReply 完成` → 明细 → PASS。

通过标准是明细五项全部为 `true`：

```json
{"项2_ipcWake":true,"项2_wakeSpeak":true,"项3_reAsk":true,"项3_confirm":true,"项3_gotReply":true}
```

任一 `false`、`SKIP(voiceBusy)` 或只有启动日志没有最终结果，都不能宣称通过。`SKIP(voiceBusy)` 先等待当前播报/语音流程结束再单独重跑；卡在唤醒状态时先查麦克风与 `spotter ready`，卡在回复时查 8000 和 `%APPDATA%\声行\backend.log`（独立 profile 时则查该 profile 下的 `backend.log`）。

### 4. 手动单项测试

已打开桌宠 DevTools 时可直接调用：

```js
await window.__petTest.selfTest()
await window.__petTest.ipcWake()
await window.__petTest.wakeSpeak('测试播报')
window.__petTest.lowConf('明天的日程')
window.__petTest.answerConfirm('是')
window.__petTest.events()
```

`lowConf` 返回 `false` 表示 `voiceBusy`，不要连续强塞。自动触发有去重守卫，主进程 IPC 与渲染进程 env 两条路径同时到达也只跑一趟；不要因看到「自检已排期，跳过重复触发」而再次重启。

### 5. 清理临时实例

只结束命令行包含本次 `--user-data-dir` 路径的 **`electron.exe`** 进程（同时校验 `Name -eq 'electron.exe'`，必要时排除当前 `$PID`），不按进程名批量杀，也不删除真实的 `%APPDATA%\声行`。不要只按命令行文本匹配而不过滤进程名：执行清理的 PowerShell 自身命令行里就写着该 profile 路径，会被一并匹配并 `Stop-Process`，表现为命令 `exit -1` 且只输出第一行；这不是清理失败，排除自身后重新核查即可。启动前若 8000 已有监听，它属于用户原实例，清理时保留；只有确认 8000 是临时实例新起的 `uvicorn main:app` 且不再需要时，才按监听 PID 停止。确认进程退出后，可删除本次创建的临时 profile；不要把其中的 `calendar.db`、会话或日志误当成用户真实数据。

本技能的普通启动通过标准仅覆盖「构建/语法检查、应用启动、窗口存在、后端可访问」；只有执行并通过上述自检，才能额外声称项2/项3 回归通过。它不自动证明其他业务修复正确，也不替代单元测试、接口断言或用户要求的截图/交互验证。完成后向用户简要报告构建结果、窗口 PID、API 状态、自检五项明细和仍存在的警告；若业务验证未做，应明确说明。

## 常见异常

- `Unable to move the cache: 拒绝访问 (0x5)`：旧 Electron 实例仍占用用户数据或缓存。回到第 3 步彻底清理后再启动，不要反复强开新实例。
- 新实例没有 `==== main 启动 ====`、没有窗口且很快退出：先查同 userData 的现有声行实例和单实例锁，不要把它当成前端构建失败。需要保留旧实例时用独立 `--user-data-dir`，否则按 watchdog 顺序清理后只启动一个目标实例。
- 开发版与 `build\preview\声行.exe` 互相被拉起：两者可能共用 `%APPDATA%\声行\watchdog` 状态。先写 `normal-stop.flag`，核验并停止旧主进程和对应 watchdog，再清理 8000；不要同时保留两套实例反复抢锁。
- 窗口存在但接口失败：查后端日志与 8000 端口；不要把旧后端误判为新代码已生效。
- 构建成功但界面没变：dist 模式确认加载的是本次 `dist/index.html` / `dist/pet.html`；Vite 模式确认 `ELECTRON_DEV=1` 且 5173 可通过 `127.0.0.1` 访问。必要时重启。
- 收到旧后台命令的 failed 通知：若该命令对应已被主动停止的旧实例，属于预期结果。以当前 WMI 启动的进程和端口验证为准。
- 训练进程（`llamafactory-cli`、`training/eval_student.py` 等）及其 Python 解释器不是本项目后端。严禁按 `python.exe`、`.venv` 或命令行中的 `calendar_backend` 批量结束它们；只处理 8000 上命令行同时含 `uvicorn` 和 `main:app` 的监听进程。

## 不做的事

- 不提交 git，不自行提交构建产物。
- 不为了验证而清空用户真实会话或日程。
- 不用 `curl` 别名；PowerShell 中使用 `Invoke-RestMethod` / `Invoke-WebRequest -UseBasicParsing`，复杂 JSON 检查可调用项目 `.venv` 的 Python。

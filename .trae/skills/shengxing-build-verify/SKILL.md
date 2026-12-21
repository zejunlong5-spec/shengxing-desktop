---
name: shengxing-build-verify
description: 构建并验证 D:\timeplay 声行 Electron 应用，覆盖打包、WMI 启动、崩溃恢复，以及停止词、剪贴板、TTS、watchdog 离线回归。用户要求重新打包、构建后验证、跑自动回归、演练 watchdog 或排查闪退时使用。不要用于无需出包的纯 Python 函数调试。
---

# 声行构建与冒烟验证

把本项目反复执行的「停应用 → 打包 → 脱离终端启动 → 验证 watchdog/后端/崩溃日志」固化成确定性流程。



## ⚡ 一键 build → asar → 覆盖安装目录 → 重启

**角色：frontend / build-verify / release-manager 都能用这条链路**

脚本在 `.trae/agent-team/scripts/build_and_pack.py`，Python 写的，不依赖 PowerShell 签名：

```bash
# 最简用法（自动检测 asar 是否落后 git HEAD，落后才重打）
python build_and_pack.py

# 强制重打（不管时间差）
python build_and_pack.py --force

# 打完自动重启声行
python build_and_pack.py --force --restart

# 只检查版本差，不打包
python build_and_pack.py --dry-run
```

**4 步全自动**：
1. `npm run build`（vite 前端产物 → dist/）
2. @electron/asar pack（dist + electron + package.json → app.asar）
3. 覆盖 `D:	imeplay\ShengXingesourcespp.asar`（自动 backup 旧的）
4. 验证 asar 内容包含关键代码（executeAction / computerControl）

**daemon 每 30 轮自动调**：`team_daemon.py` 里 `run_py("build_and_pack.py")`，脚本内部 check git HEAD time vs asar mtime，差 > 60s 才实际重打。

## 一键执行

脚本在 `scripts/smoke-test.ps1`。为避免 PowerShell 5 拦截未签名 `.ps1`，不要修改全局执行策略，用 scriptblock 在当前会话执行：

```powershell
$sb = [scriptblock]::Create((Get-Content -Raw '<技能目录>\scripts\smoke-test.ps1'))
& $sb -Build -CrashTest
```

用 scriptblock 执行时必须显式传 `-SkillScriptsDir`（此时 `$PSScriptRoot` 为空）：

```powershell
$skillScripts = '<技能目录>\scripts'
$sb = [scriptblock]::Create((Get-Content -Raw (Join-Path $skillScripts 'smoke-test.ps1')))
& $sb -Build -SkillScriptsDir $skillScripts
```

参数：

- `-Build`：执行 electron-builder 并清理旧的 `win-unpacked`。不带则只重启并验证现有包。
- `-Vite`：打包前先跑 `vite build`。若发现 `frontend/src` 新于 `frontend/dist`，即使未指定也会自动启用，防止旧 dist 被打包。
- `-CrashTest`：额外强杀主进程，验证 watchdog 自动清后端并重启。
- `-ProjectRoot`：默认 `D:\timeplay\TimePlay`；r8 隔离发布源为 `D:\timeplay\build\r8-source`。
- `-OutDir`：默认 `D:\timeplay\build\preview\win-unpacked`；r8 为 `D:\timeplay\build\r8-release\win-unpacked`。
- `-BuilderConfig`：默认 `electron-builder.preview.yml`；r8 使用 `electron-builder.r8.yml`。
- `-VerifyOnly`：不停止、不重启应用，只检查 `resources/app.asar`，并拒绝把其他 release/开发实例误当成 `OutDir` 的运行证据。适合排查“正在运行的版本是否含修复”。
- `-RequireFreshDist`：额外要求 `dist` 不旧于 `src`，且 asar 内全部 dist 文件与当前 `dist` 逐字节一致。
- `-DebugPort`：以指定 CDP 端口启动，并验证真实页面宽度及聊天进入/重入后位于最新消息，例如 `-DebugPort 9225`。
- `-SkipFrontendCheck`：仅用于明确的历史/调试包，跳过前端产物门禁；正常发布不要使用。

完整前端改动后的发布验证：

```powershell
& $sb -Build -Vite -CrashTest -SkillScriptsDir $skillScripts -DebugPort 9225
```

只检查 r8 当前包（不重启正在使用的应用）：

```powershell
& $sb -VerifyOnly -RequireFreshDist `
  -ProjectRoot 'D:\timeplay\build\r8-source' `
  -OutDir 'D:\timeplay\build\r8-release\win-unpacked' `
  -SkillScriptsDir $skillScripts
```

### 前端产物防回退门禁

`verify-frontend-artifacts.cjs` 直接读取 `app.asar`，不是只检查源码。它覆盖：

- `dist/index.html`、JS/CSS 入口存在；
- 不存在编译后的 `body.mode-care{width:280px}`；
- `.volume-control` 保留完整后代选择器；
- 聊天滚动含下一帧校正、监听 messages 数组引用、进入页面触发滚底；
- `--require-fresh-dist` 或提供 `--dist` 时，asar 内 dist 与本地构建产物逐文件 SHA-256 一致；
- `--cdp-port` 检查真实 DOM 宽度；加 `--require-chat-bottom` 会实际执行“返回首页→进入聊天”，要求消息列表距底部不超过 40px。

preview、正式版、r8 与 r9 隔离源的 builder 配置已接入 `verify-after-pack.cjs`；后续新建 rN 发布配置时也必须保留该 `afterPack`。**afterPack 非零会直接让 electron-builder 失败**；遇到该错误必须先重新执行 `vite build`，不能跳过验证出包。`tools/sync-asar.js` 在替换 asar 前也运行同一校验，失败时保留旧包；项目内旧的 `.trae/skills/shengxing-build-verify/scripts/build-verify.ps1` 在 electron-builder 成功后、启动应用前同样执行 `--require-fresh-dist` 校验。仅在明确制作历史调试包时，才可设置 `SX_SKIP_FRONTEND_VERIFY=1`。

只改后端 Python：

```powershell
& "D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\python.exe" -m py_compile "<改动的.py>"
& $sb -Build
```

## 离线自动回归

修改停止词、剪贴板解析、TTS、watchdog 后，先跑这套**确定性离线测试**：不访问 edge-tts/DashScope，不操作真实应用或 8000 端口。

```powershell
$skillScripts = '<技能目录>\scripts'
$rb = [scriptblock]::Create((Get-Content -Raw (Join-Path $skillScripts 'run-regressions.ps1')))
& $rb -ScriptsDir $skillScripts
```

可用 `-SkipBusiness` / `-SkipTts` / `-SkipWatchdog` 跳过某组；`-ProjectRoot` 默认 `D:\timeplay\TimePlay`。通过标志为 `REGRESSION_RESULT=PASS (3 suites)` 且退出码 0；任何一组失败都必须修复后再打包。

测试文件与覆盖范围：

- `business-regression.mjs`：直接加载生产模块 `frontend/src/pet/stopPhrases.js`、`frontend/electron/clipboardText.cjs`。覆盖「就这样」、最长匹配、末尾标点、剥离、长句误触发、非字符串剪贴板；并断言 `pet/main.js` 和 `electron/main.cjs` 确实接入了共享模块，防止实现被外部覆盖后测试仍在测旧副本。
- `tts-regression.py`：用假 `edge_tts.Communicate` 和假 `httpx.Client` 加载真实 `calendar_backend/tts.py`。覆盖 1006 失败后以同一音色重试、0.5/1.0s 退避、空音频重试、音色/语速映射、空 `DASHSCOPE_API_KEY` 时在创建 HTTP 客户端前失败、有 key 时 DashScope 兜底仍可用。
- `watchdog-regression.mjs`：用临时目录、假父进程和假应用跑真实 `watchdog.cjs`。覆盖正常退出标记不重启、崩溃后重启、重启子进程不继承 `ELECTRON_RUN_AS_NODE`、60 秒内 5 次上限、过期重启历史不阻塞。
- 真实应用的崩溃重启另由 `smoke-test.ps1 -CrashTest` 覆盖。

## 必须遵守的关键点

1. **打包前先写 normal-stop.flag 再杀主进程**。否则 watchdog 会在约 5 秒内把应用重新拉起，导致 `win-unpacked` 文件被占用、清理或打包失败。脚本已自动处理。
2. **打包版和 `node_modules\electron\dist\electron.exe` 开发版共用同一个单实例锁**。残留的开发实例会让新打包版只聚焦旧窗口然后退出，造成"启动成功"的假象。脚本会清理命令行指向 `ProjectRoot` 的 electron 主进程，并强制校验 state.json 的 `appExe` 等于本次 `OutDir` 下的 exe，不匹配直接失败。
3. **不要用 `Get-Process python | Stop-Process` 杀全部 Python**，可能误伤无关项目（例如训练环境的 llamafactory）。只杀 state.json 里的 `parentPid`、`backendPid` 及其进程树，或可执行文件位于本项目目录的进程。
4. **长路径清理用 robocopy 镜像空目录**，不要用 `Remove-Item -Recurse` 硬删深层 `.venv`（超过 260 字符会失败）。robocopy 退出码 `0-7` 都算成功，`>=8` 才是失败。
5. **electron-builder 偶发 transient ENOENT（旧 hash 文件）**，原样重试一次通常成功；只有退出码为 0 才能宣称打包成功。
6. **验证常驻必须用 WMI 启动**：`Invoke-CimMethod Win32_Process Create`。从 TRAE Shell 用 `Start-Process` 启动的进程仍在终端 Job Object 中，命令结束后整棵进程树会被回收，造成「无崩溃日志却消失」的假象。用户从资源管理器双击不受影响。
7. **不要添加 `disable-gpu-compositing`**：桌宠是透明窗口，依赖 DWM 合成，加了会导致主进程启动后秒崩且无日志。`AudioServiceOutOfProcess` 也不要改成进程内。
8. 完成标准是可核对的证据，不是「进程数 > 0」：electron-builder 退出码 0、`resources/watchdog.cjs` 存在、8000 端口监听、`/api/llm/status` 返回 200、state.json 的 appExe 与本次包一致且 parentPid 存活、至少一个 watchdog 进程、crash.log 无新增 `render-process-gone`。

## 日志位置

- `D:\timeplay\crash.log`：主进程 diag、渲染进程 console、watchdog 日志；时间为 **UTC**。
- `%APPDATA%\声行\backend.log`：uvicorn 后端日志；时间为本地时间。
- `%APPDATA%\声行\Crashpad\reports\*.dmp`：本地原生崩溃 minidump（`crashReporter` 已启用，`uploadToServer:false`，不上传）。若启动时传了自定义 `--user-data-dir`，dump 在对应 profile 的 `Crashpad\reports` 下。文件头应为 `MDMP`，可用 cdb/WinDbg 分析崩溃模块。
- `%APPDATA%\声行\watchdog\state.json`：parentPid、backendPid、appExe、端口。
- 同目录 `normal-stop.flag`：存在表示正常退出，watchdog 不重启；新实例启动时清除。
- 同目录 `state.json.restarts.json`：60 秒窗口内的重启时间戳，超过 5 次停止自动重启。

## 崩溃恢复层级

- 渲染进程崩溃：`attachCrashRecovery` 自动 `reload()`，8 秒冷却。
- 主进程整体消失：外部 watchdog 清残留后端、等 8000 端口释放、重启应用，60 秒内最多 5 次。
- 若 watchdog 日志显示已重启但新实例随即消失，先确认新实例是否仍由 TRAE 终端 Job 派生；改用 WMI 启动再测。

## 排查渲染进程/主进程崩溃

1. 先区分三种"没了"：
   - `render-process-gone`：渲染进程崩，应有自动 reload 日志。
   - `child-process-gone`（GPU/Audio/Network/Video Capture）：通常是系统 GPU/音频链路异常的上游信号。
   - 进程消失且 crash.log 无新记录：可能是主进程 native 崩溃，也可能是终端 Job 回收；先看 watchdog 心跳与是否出现新的 `==== main 启动 ====`。
   - `render-process-gone` 行现在带 `pid=` 和 `url=`；同时检查 `Crashpad\reports` 是否有对应时间的 `.dmp`。无 dump、无 WER、无系统异常且恰好发生在打包清理/`taskkill /T` 时间段的，可能是测试脚本强杀进程树，不能算作自然复现。
2. 查 NVIDIA TDR（`nvlddmkm` Id=153，系统日志为本地时间，crash.log 为 UTC，相差 8 小时）：

```powershell
Get-WinEvent -FilterHashtable @{LogName='System'; StartTime=(Get-Date).Date} |
  Where-Object { $_.Id -eq 153 -and $_.ProviderName -match 'nvlddmkm' }
```

3. 本机为 RTX 5070 Laptop + AMD 610M 核显；2026-12-10 已从 591.86 更新到 **621.47**（驱动版本 `32.0.16.2147`）。若再次频繁 TDR，建议检查温度/供电、重启完成待处理的驱动文件替换，或尝试让应用走核显。
4. 不要重新引入 `disable-gpu-compositing` 或进程内音频（见上文第 7 条）。

## 已修逻辑与回归入口

下表四项已纳入 `run-regressions.ps1`；`smoke-test.ps1` 只负责真实应用/后端/打包链路，不替代这些函数级断言。

| 修复点 | 生产代码位置 | 自动回归 |
|---|---|---|
| 停止词「就这样」及最长匹配 | `frontend/src/pet/stopPhrases.js`（`matchStopPhrase` / `stripTrailingStopPhrase`），由 `pet/main.js` 导入 | `business-regression.mjs`；真实 Vosk 识别可选用 WAV 调 `/api/voice/asr-partial` 抽测 |
| edge-tts 1006 重试且不更换音色；空 DashScope key 直接跳过 | `calendar_backend/tts.py` 的 `_synthesize_edge` / `synthesize` | `tts-regression.py`（全假网络边界）；上线后可再请求 `/api/voice/synthesize` 确认真实 `audio/mpeg` |
| 剪贴板非字符串导致 `text.match is not a function` 刷屏 | `frontend/electron/clipboardText.cjs`，由 `main.cjs` 的 `startClipboardWatch` 和 IPC 调用 | `business-regression.mjs`；运行时可观察 crash.log 不再每 1.5 秒出现该 TypeError |
| watchdog 正常退出不重启、崩溃重启、60 秒 5 次上限、清除 Node 模式环境变量 | `frontend/electron/watchdog.cjs` | `watchdog-regression.mjs` + `smoke-test.ps1 -CrashTest` |

注意：`business-regression.mjs` 会校验 `main.js` 的导入/调用。若该文件被另一个 IDE/会话覆盖回旧实现，测试会失败；应基于最新文件重新应用最小接入，不要覆盖对方新增的无关功能。

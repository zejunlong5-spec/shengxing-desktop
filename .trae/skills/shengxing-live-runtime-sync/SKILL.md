---
name: shengxing-live-runtime-sync
description: 把源码修复热同步到声行正在运行的 build 预览/发布副本并重启验证，重点排查小伴自动打开的携程或 12306 链接站点、日期错误。用户说改了没生效、桌宠仍走旧逻辑、定位当前运行版本、同步 build 副本或复验外部订票跳转时使用。开发版重启用 shengxing-dev-restart，出新安装包用 shengxing-build-verify。
---

# 声行运行副本热同步与订票链接验收

主源码通常是 `D:\timeplay\TimePlay`，但用户实际运行的可能是 `D:\timeplay\build\r*-source`、`r*-release*\win-unpacked` 等独立副本。**改主源码不等于运行实例已更新**。先确认运行路径，再决定同步哪里，禁止只凭 8000 端口或窗口标题判断。

## 最短执行路径

1. 运行 `scripts/inspect-live-runtime.ps1`，取得当前桌宠 `ExecutablePath`、8000 监听 PID 及其命令行、watchdog。
2. 从桌宠 exe 路径推导运行后端目录：
   - 打包版：`<win-unpacked>\resources\calendar_backend`
   - source 预览版：`<r*-source>\calendar_backend`
3. 用修复标记比较主源码与运行副本，例如 `Select-String -Pattern '_restore_explicit_train_stations'`。标记为 0 说明副本未包含修复。
4. 只复制本次改动的 `.py` 文件到运行后端，使用该副本自己的 `.venv\Scripts\python.exe -m py_compile <files>` 检查。不要复制 `.env`、数据库、`models` 或整目录覆盖。
5. 前端先查 `resources\app.asar` 内的 `electron/main.cjs` 和 `dist/assets` 是否已经包含新构建；若已包含，不要重打包 asar。宠物和 AgentChat 是直接 `openExternalUrl(回复中的原始 URL)`，后端链接修复后通常无需改 asar。
6. 需要重启时优先完整退出当前桌宠与 watchdog，再用 `Start-Process` 启动目标 `声行.exe`，让 Electron 自己拉起并持有后端。不要依赖 TRAE 后台 shell 长期运行 uvicorn；其进程树可能被回收，表现为端口短暂就绪后又消失。
7. 通过**正在运行的 8000** 调 `/api/agent/chat` 做真实 agent 验证，检查最终回复里的 URL，而不是只测独立 Python 函数。验证后清理新建的 `chat_messages` / `chat_sessions`，不要动用户历史。
8. 汇报实际运行路径、同步文件、重启结果、URL 断言和未覆盖的真人点击。不要声称用户桌面已点击验证。

## 路径与进程识别

```powershell
& "D:\timeplay\TimePlay\.trae\skills\shengxing-live-runtime-sync\scripts\inspect-live-runtime.ps1"
```

脚本只读。若 PowerShell 5 对 CIM 查询报错，改用：

```powershell
Get-CimInstance Win32_Process -Filter "Name='声行.exe'" |
  Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine
netstat -ano | Select-String ':8000.*LISTENING'
```

注意：

- 多个版本可能共用 `%APPDATA%\声行` 和 8000。后启动的实例可能清理并接管旧后端，因此几分钟前的 PID 不能复用，必须重新查询。
- `uvicorn` 的父/子进程可能分别是 `.venv\Scripts\python.exe` 启动器和 uv 全局解释器；按监听 PID 的命令行与工作目录确认，不要按 `python.exe` 进程名批量结束。
- 看到 `electron-builder`、`vite build` 或打包清理脚本正在运行时，不要同时覆盖同一 `win-unpacked`。先等待构建结束或询问用户。

## 重启纪律

完整重启打包版前，先确认 watchdog：

```powershell
Get-CimInstance Win32_Process -Filter "Name='声行.exe'" |
  Where-Object { $_.CommandLine -match 'watchdog' }
```

- 若只需要后端加载新代码，可停止 8000 上命令行同时含 `uvicorn` 和 `main:app` 的进程树；部分版本的 Electron 会重新拉起后端，但不要假设一定如此。
- 若后端没有自动恢复，不要反复用 TRAE 后台命令拉起。核对 watchdog 后退出当前桌宠，再启动目标 exe，让主进程重建后端。
- 不盲目按 state.json 的旧 PID 杀进程；必须核验当前 `ExecutablePath`。
- 训练进程、LLaMA-Factory、其它 Python 服务不属于本流程，禁止结束。

## 订票链接的已知正确口径（2026-12 实测）

### 携程

有效格式（`from`/`to` 为大写机场三字码转小写，**不带尾缀 0**，连字符在 `oneway-` 后）：

```text
https://flights.ctrip.com/online/list/oneway-wuh-tfu?depdate=2026-12-12&cabin=y_s_c_f&adult=1&child=0&infant=0
```

以下旧格式会被重定向到携程机票首页，并显示无关的默认/历史机场（例如 PKX、PEK），不能据此判断用户实际出发地：

```text
/online/list/oneway/wuh0-tfu0
/online/list/oneway-wuh0-tfu0
```

浏览器验收标准是搜索表单显示正确出发/到达机场和日期，而不只是 HTTP 200。相关生成点：`calendar_backend/routes/flights.py` 的 `_ctrip_url`、`frontend/electron/main.cjs` 的 `ctripListUrl`、`frontend/src/components/AgendaPanel.vue` 的 `openCtrip`。

### 12306

```text
https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc&fs=<站名>,<电报码>&ts=<站名>,<电报码>&date=YYYY-MM-DD&flag=N,N,Y
```

- `南京站` 必须是 `南京,NJH`；只有裸城市「南京」才按默认枢纽规则可能落到 `南京南,NKH`。
- `武汉东` 是 `武汉东,LFN`，不要退化成 `武汉,WHN`。
- 日期必须是用户指定日期。agent 工具历史上只读 `start_date/end_date`，LLM 常传 `date`；忽略后会退化成今天起多天，再按车次量排序可能把后面的日期顶到 `days[0]`。

## Agent 站名与日期防线

- `agent/agent.py` 的 `_restore_explicit_train_stations` 在执行 `query_trains` 前，用**当前这一轮用户原话**纠正 `from_station/to_station`：用户明确说具体站时，即使 LLM 传了同城另一个站也以原话为准；用户只说城市时不干预。
- `agent/tools.py` 的 `_query_trains` 将 `date` 映射到 `start_date`；有出发日期但无 `end_date` 时按单日查询（`end_date=start_date`）。
- `agenda/train_query.py` 多日结果始终按请求日期先后排序，不得按 `available_count` 把后续日期顶到第一天。
- 这些是确定性兜底，提示词仍应要求 LLM 原样保留具体站名。

## 真实 agent 链接断言

用运行中的服务新建临时会话并提问，然后从 `reply` 提取 URL。至少断言：

```python
# 机票
"oneway-wuh-tfu" in ctrip_url and "depdate=2026-12-12" in ctrip_url
# 火车（URL 编码前可先 urllib.parse.unquote）
"fs=南京,NJH" in decoded and "ts=武汉东,LFN" in decoded and "date=2026-12-12" in decoded
```

临时会话清理（只删本次 `session_id`）：

```python
con.execute("DELETE FROM chat_messages WHERE session_id=?", (sid,))
con.execute("DELETE FROM chat_sessions WHERE id=?", (sid,))
```

不要删除 tool 消息以外的真实历史；这里清理的是本次新建的验证会话。若用户正在使用应用，避免连续注入验证消息，等当前语音/回复流程结束再测。

## 前端 asar 检查

```powershell
$asar = 'D:\timeplay\TimePlay\frontend\node_modules\@electron\asar\bin\asar.js'
node $asar list <app.asar> | Select-String '^\\electron\\main\.cjs$|^\\dist\\index\.html$'
```

`extract-file` 会输出到当前目录的同名文件（例如 `main.cjs`），不是保留 `electron\` 目录。检查完删除临时文件。确需改 asar 时先备份，再解包、替换、重打包并实际启动验证；若只是后端生成的外部 URL 有误，不必动 asar。

## 完成标准与边界

- 运行副本含修复标记且 `py_compile` 通过。
- 目标版本的桌宠进程路径与 8000 后端一致；通过运行中服务完成至少一次真实 agent 断言。
- 相关后端测试通过；若改了 Vue/Electron 源码，前端测试和 build 也通过。
- 明确区分「API/agent 已验证」与「用户真人麦克风、桌面鼠标点击已验证」。后者未由 AI 执行时必须如实说明。
- 不提交 git，不修改系统麦克风/音量设置，除非用户明确要求。

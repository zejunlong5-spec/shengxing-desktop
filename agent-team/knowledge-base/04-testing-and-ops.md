# 测试、构建、发布与弹窗治理手册

## 1. 测试命令

### 后端 pytest（在 `calendar_backend` 目录下执行）

```powershell
cd D:\timeplay\TimePlay\calendar_backend
.\.venv\Scripts\python.exe -m pytest -q
```

单测示例：`pytest tests/test_sign_hands.py tests/test_vision_read_screen.py tests/test_vad_service.py -q`

### 前端 vitest

```powershell
cd D:\timeplay\TimePlay\frontend
node node_modules/vitest/vitest.mjs run src
```

### Electron 主进程测试

```powershell
cd D:\timeplay\TimePlay\frontend
node --test electron/*.test.cjs
```

### 语法与构建检查

```powershell
node --check frontend/electron/main.cjs
node --check frontend/electron/watchdog.cjs
node node_modules/vite/bin/vite.js build      # 产物 frontend/dist
```

## 2. 构建与安装（最新安装包）

1. 构建前端：`cd frontend && node node_modules/vite/bin/vite.js build`
2. 打包安装包：`node node_modules/electron-builder/cli.js --win --x64`
   - 配置见 `frontend/electron-builder.yml`。
   - 输出：`frontend/dist-electron/声行安装程序.exe`（NSIS，非一键安装，可选目录）。
   - `afterPack` 会运行 `verify-after-pack.cjs`：校验 asar 内前端产物与源码一致、校验打包运行时完整性，失败会中止构建。
3. 安装/更新：先正常退出正在运行的声行（不要用 `release.ps1` 全量杀 node/python），
   再运行安装程序并选择 `D:\timeplay\ShengXing`（与既有安装目录一致，快捷方式与卸载信息会更新）。
4. 安装后验证：
   - `D:\timeplay\ShengXing\声行.exe` 存在，`resources\app.asar` 时间戳为本次构建。
   - `resources\calendar_backend\python-runtime\python.exe` 存在。
   - `curl http://127.0.0.1:8000/api/health` 返回正常。
   - 桌面快捷方式 `声行.lnk` 的 Target 指向 `D:\timeplay\ShengXing\声行.exe`，IconLocation 指向存在的 `app-icon.ico`。

> 注意：`release.ps1` 会杀掉机器上所有 node/python 进程，**不要**在用户或其它任务运行期间使用。
> 日常增量同步可用 `.trae/agent-team/scripts/build_and_pack.py --install-root D:\timeplay\ShengXing --restart`（只更新 asar 并重启声行）。

## 3. 安装目录清理（清理师白名单）

可清理：
- `D:\timeplay\ShengXing\resources\` 下的 `app.asar.bak*`、`app.asar.last`、`app.asar.pre_patch.bak`、`app.asar.hotfix.*.bak`、`_asar_extract/`、`_asar_tmp/`、`app.asar.unpacked.bak.*`、`python-runtime.bak/`
- `D:\timeplay\TimePlay\calendar_backend` 与 `frontend` 下的 `__pycache__/`、`*.pyc`
- `D:\timeplay\TimePlay\frontend\_asar_build/`（构建临时目录）

不可清理：`%APPDATA%\声行\calendar.db`、`.env`、模型权重、用户数据、`resources\calendar_backend` 与 `python-runtime` 本体。

## 4. 弹窗治理检查

```powershell
# 1) 当前是否有可见的控制台进程（排除白名单后应为空）
python .trae\agent-team\scripts\popup_killer.py --once --dry-run

# 2) 检查 Electron 主进程 spawn 是否都带 CREATE_NO_WINDOW / windowsHide
Select-String -Path frontend\electron\*.cjs -Pattern "CREATE_NO_WINDOW|windowsHide"
```

要点：
- 后台守护统一 `pythonw.exe` + `CREATE_NO_WINDOW`。
- `popup_killer.py` 按完整路径放行声行自己的 python，避免"杀后端 → 守护重启 → 再弹窗"的循环。
- 发现新弹窗来源时，先查父进程链再决定加白名单还是修 spawn 参数，不要直接扩大白名单。

## 5. 团队守护与自启动

```powershell
python .trae\agent-team\scripts\team_daemon.py --daemon
python .trae\agent-team\scripts\team_daemon.py --status
python .trae\agent-team\scripts\team_daemon.py --stop
```

- 日志：`%APPDATA%\声行\team_daemon.log`
- 派单：`%APPDATA%\声行\role_inbox\<角色>.jsonl`，事件流 `team_events.jsonl`
- 自启动：`HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ShengXingTeamDaemon`
- 不要在无人值守时重复执行 `install_team_autostart.py`，历史上曾因循环 spawn 出问题（见提交 `12ac8a2`）。

## 6. 发布前检查清单

- [ ] `pytest` 全绿；`vitest` 全绿；`node --test` 全绿
- [ ] `vite build` 成功；安装包构建通过 `afterPack` 校验
- [ ] 安装后 `/api/health` 正常、主窗口与桌宠可打开
- [ ] 图标正常（exe、桌面快捷方式、开始菜单）
- [ ] 无控制台弹窗
- [ ] 无密钥/数据库/模型进入暂存区
- [ ] 提交并推送 GitHub + Gitee，工作区干净

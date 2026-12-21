---
name: shengxing-popup-silent-guard
description: 声行弹窗盯哨。实时巡检系统中弹出的控制台黑窗口，识别异常来源并写报告，由巡警每 2 分钟跑一次。当用户说弹窗、黑窗口、terminal popup、盯弹窗时触发。
---

# 弹窗盯哨 Popup Watcher

## 职责

- 每 2 分钟一次巡检系统中所有 **cmd.exe / powershell.exe / python.exe / conhost.exe** 进程
- 过滤允许名单（声行/守护/清理师/Trae shell integration 等自己 spawn 的）
- 异常弹窗写报告到 `%APPDATA%\声行\popup_watcher_report.md`，日志到 `popup_watcher.log`
- 只**记录**不杀进程；需要杀的话由巡警决定

## 运行

```bash
python "<SKILL_DIR>/scripts/popup_watcher.py" --once     # 单次巡检
python "<SKILL_DIR>/scripts/popup_watcher.py" --daemon   # 常驻模式（60s 一轮）
```

## 判定逻辑

| 宿主命令行含关键字 | 判定 |
|-----------------|------|
| `team_daemon.py / daemon_guard.py / popup_watcher.py / patrol.py / cleaner.py` 等 | ✅ 允许（声行团队 spawn） |
| `uvicorn main:app` | ✅ 允许（声行后端，pythonw.exe PE 不弹） |
| `shellIntegration / Get-CimInstance` | ✅ 允许（Trae/PowerShell 自己 spawn） |
| `Doubao / sandbox_runtime / Doubao MCP` | ⚠️ 异常（豆包沙箱拉起的 MCP） |
| `cmd.exe /d /s /c jianying-mcp` | ⚠️ 异常（剪映/ProcessOn MCP） |
| 任何 `cmd.exe` 裸跑 | ⚠️ 异常 |

## 静默修法（参考 popup_watcher_report.md 末尾）

| 宿主 | 修法 |
|------|------|
| Python 后端 | 把入口 python.exe 覆盖成 pythonw.exe（PE=WINDOWS 子系统） |
| Node spawn | `spawn({ windowsHide: true })` —— 仅对 WINDOWS 子系统宿主有效 |
| PowerShell | `Start-Process -WindowStyle Hidden -FilePath ...` |
| 计划任务 | Action 的 Command 直接用 `pythonw.exe` 而不是 `python.exe` |

## 安全边界

- 只读巡检，不杀任何第三方进程
- 不拦截用户手动开的 cmd.exe
- 异常弹窗超过 3 个时升级为 WARN 事件，派单给架构师/开发

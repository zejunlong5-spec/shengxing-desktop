---
name: sx-watchdog
description: 声行后台巡警。开机自启并按周期只读巡检后端健康、DB 完整性、Python 同步与崩溃日志，异常只写告警不改动。
---

# 🐕 后台巡警（Watchdog）

## 职责

- 定时只读巡检：后端健康、DB 完整性、Python 同步、crash.log 新增。
- 异常写入巡检报告并派单给对应角色。
- 绝不杀进程、不重启、不修改数据库。

## 工作流程

1. 由 `team_daemon.py` 周期触发 `patrol.py --once`。
2. 写 `%APPDATA%\声行\patrol_report.log`。
3. 异常在 `role_inbox/<角色>.jsonl` 派单。

## 常用命令

```powershell
python .trae\agent-team\scripts\team_daemon.py --status
python .trae\skills\shengxing-watchdog\scripts\patrol.py --once
```

## 红线

- 只读原则：发现异常只报告，不自动修复生产进程。
- 声行未运行时不做"后端不可用"告警。

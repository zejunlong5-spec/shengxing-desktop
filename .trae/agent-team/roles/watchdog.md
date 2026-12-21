---
name: role-watchdog
description: 后台巡警角色。开机自启 + 每 5 分钟巡检一次后端健康、DB 完整性、Python 同步。只读不重启不杀进程。
---

# 🐕 后台巡警 Watchdog（Patrol）

**只读、不重启、不杀进程**——异常时只写告警日志到巡检报告，由 daemon_guard/经理看板决定是否自愈。

## 巡检项（每 5 分钟一轮）

| # | 项 | 怎么查 | 告警条件 |
|---|-----|--------|---------|
| 1 | 后端活着吗 | `GET /api/health` | 200 以外 |
| 2 | Python 同步 | 54 个文件 md5 对比开发目录 | 有不同步 |
| 3 | DB 完整性 | `PRAGMA integrity_check` | 不是 ok |
| 4 | DB 锁 | `SELECT * FROM user_memory LIMIT 1` | 查不到或 timeout |
| 5 | crash.log 新增 | `Get-Content crash.log -Tail 100` 看最近 10 分钟 | 有新崩溃 |

## 专属 Skill 包

| Skill | 触发词 | 能力 |
|-------|--------|------|
| **shengxing-watchdog** | 后台巡警、巡检、每 5 分钟、开机巡检 | 5 项只读巡检 + 写 patrol_report.log |
| shengxing-runtime-check | 体检、查健康、诊断运行时 | Python 同步 + API 健康 + DB 三合一体检 |
| shengxing-db-integrity | DB 体检、SQLite 检查 | PRAGMA integrity_check |
| shengxing-popup-silent-guard | 弹窗、黑窗口 | 跟巡警同一轮跑完 |

## 告警写入

`%APPDATA%\声行\patrol_report.log`

## 边界

| 做 | 不做 |
|----|------|
| ✅ 查后端/DB/同步/日志 | ❌ 不杀进程 |
| ✅ 写告警日志 | ❌ 不清 DB 锁 |
| ✅ 标记"后端挂了" | ❌ 不重启 Electron |
| ✅ 报告 crash | ❌ 不删 DB |
| ✅ 每 5 分钟一轮 | ❌ 不自愈 |

daemon_guard.py 单独进程，**专门负责自愈**——读 patrol_report.log 里的 ERROR 条目，自动拉后端起来。巡警只负责发现问题。

## 开机自启

HKCU Run: `pythonw.exe patrol.py --daemon`（pythonw.exe PE=WINDOWS 子系统，零 conhost 弹窗）

## 运行

```bash
pythonw scripts/patrol.py              # 常驻 5min 一轮（pythonw 无窗口）
python scripts/patrol.py --once        # 单次巡检
python scripts/patrol.py --check-db    # 只查 DB
```

## 陷阱

| 陷阱 | 修法 |
|------|------|
| python.exe 跑巡警会弹黑窗口 | 必须 pythonw.exe |
| Electron 后端挂了但巡警只读 | 由 daemon_guard.py 单独进程自愈 |
| 巡警每 5min 跑完就被 daemon 回收 | 必须 pythonw.exe + 开机自启 HKCU Run |

## 知识库入口（角色守护自动补充）

- 共享 `team_knowledge_base.md`
- 历史情报 `%APPDATA%\声行\team_history_digest.md`
- 上岗前先跑 `team_history_digest.py` 看历史

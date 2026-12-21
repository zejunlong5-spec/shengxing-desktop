---
name: shengxing-watchdog
description: 声行后台巡警。开机自启 + 每 5 分钟巡检一次后端健康、DB 状态、Python 同步。异常时写告警日志到巡检报告，绝不杀进程或重启。当用户说后台巡警、巡检、watchdog、开机巡检时触发。
---

# 后台巡警

声行运行时后台巡检器——**只读、不重启、不杀进程**。

## 行为

- **触发**: 用户手动启动，或配置为 Windows 开机自启
- **频率**: 每 5 分钟巡检一轮
- **巡检项**:
  1. `/api/health` → 后端活着吗
  2. Python 同步 → 54 个文件 md5 一致吗
  3. DB 完整性 → PRAGMA integrity_check
  4. DB 锁 → 能查 user_memory 吗
  5. crash.log 新增错误 → 最近 10 分钟有新崩溃吗
- **告警写入**: `%APPDATA%\声行\patrol_report.log`
- **不做**: 不杀进程、不清锁、不重启 Electron、不改 DB

## 运行

手动启动（后台常驻，Ctrl+C 停）:
```bash
pythonw "<SKILL_DIR>/scripts/patrol.py"
```

配置开机自启（一次性）:
```bash
python3 "<SKILL_DIR>/scripts/install_autostart.py"
```

## 设计原则

巡警是**监控**不是**修复**。发现异常只写日志，让用户决定怎么处理。
修复由其他 Skill 负责：rebuild-smoke-test / runtime-check / python-sync 等。

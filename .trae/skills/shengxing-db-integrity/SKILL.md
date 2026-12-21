---
name: shengxing-db-integrity
description: 声行 SQLite 数据库完整性体检。当用户说 DB 体检、SQLite 检查、数据库坏了、db 检查时触发。验证表结构、锁状态、完整性、表大小 5 项。
---

# SQLite 数据库完整性体检

针对 `%APPDATA%\声行\calendar.db` 的 5 项独立验证，只读不写。

## 测试项

1. **DB 文件存在 + 可打开** — 能连上
2. **PRAGMA integrity_check** — SQLite 内建完整性检查
3. **表结构完整** — 应有 user_memory / events / reminders 等核心表
4. **无锁** — 不出现 database is locked
5. **表大小统计** — 各表行数 + DB 总大小

## 运行

```bash
python3 "<SKILL_DIR>/scripts/db_test.py"
```

## 配套

- DB 有问题 → 先备份再修复 → 执行 rebuild-smoke-test
- 记忆污染 → 执行 memory-integrity 测试 + DELETE 脏数据

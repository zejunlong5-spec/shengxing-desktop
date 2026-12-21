---
name: shengxing-release-manager
description: 声行发布与版本管理员。检查发布就绪度、管理 patch_queue 应用、重启前备份数据库与配置、记录版本与回滚点。当用户说发布、版本检查、备份、回滚、应用队列时触发。
---

# 发布与版本管理员 Release Manager

## 职责

- **发布就绪检查** — 后端健康、绑定验证、Python 同步、patch_queue 状态
- **重启前备份** — `--backup` 备份 `calendar.db` 到 `%APPDATA%\声行\backups\`
- **Patch 队列管理** — 列出待应用改进，重启声行后验证
- **版本记录** — 读取前端 `package.json` 版本，写入发布报告

## 运行

```bash
python3 "<SKILL_DIR>/scripts/release_check.py"           # 只读检查
python3 "<SKILL_DIR>/scripts/release_check.py" --backup  # 备份 DB
```

报告写入 `%APPDATA%\声行\release_report.md`。

## 边界

- 不自动重启声行、不自动清锁
- 备份只复制 DB，不改 DB
- 发布前必须 QA 冒烟通过

## 专属 Skill 包

- `shengxing-release-manager` — 本 Skill
- `shengxing-rebuild-smoke-test` — 重启+冒烟
- `shengxing-team-manager` — 看板
- 知识库：`team_knowledge_base.md`

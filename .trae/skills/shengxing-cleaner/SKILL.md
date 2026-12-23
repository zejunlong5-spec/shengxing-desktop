---
name: shengxing-cleaner
description: 声行后台清理师。实时监测并清理声行相关缓存/垃圾文件、检查内存占用、整理项目目录、更新 md 和介绍页、推送 GitHub/Gitee。当用户说清理、清垃圾、整理文件夹、推送、更新文档时触发。不删除数据库和用户数据。
---

# 声行后台清理师

**只清安全白名单内的垃圾，绝不碰数据库、用户数据、源码和截图原文件。**

## 职责

1. **垃圾清理** — `__pycache__`、`.pyc`、超大日志轮转（保留尾部）
2. **内存/磁盘监测** — Python/声行 进程内存 + 磁盘剩余，只报告不杀进程
3. **目录整理** — 扫描散乱文件，按 `[tag]_YYYYMMDD_原名` 归档到 `_archive/`（默认 dry-run）
4. **文档实时同步** — `doc_sync.py` 把 AgentTeam 最新事实（角色数/Skill 数/守护轮次）自动写进 README 与作品介绍页 `ProjectIntro.vue` 的标记块
5. **双端推送** — `git add -A → commit → push` 到 GitHub origin 与 Gitee gitee（`oauth2:<token>@gitee.com/...`）

> 说明：这里的"重启"指**声行软件重启**，不是电脑重启。

## 运行

```bash
python3 "<SKILL_DIR>/scripts/cleaner.py" --scan              # 只读体检（默认）
python3 "<SKILL_DIR>/scripts/cleaner.py" --clean             # 安全清理白名单
python3 "<SKILL_DIR>/scripts/cleaner.py" --organize          # 目录整理建议（dry-run）
python3 "<SKILL_DIR>/scripts/cleaner.py" --organize --apply  # 执行归档（带 [tag] 命名）
python3 "<SKILL_DIR>/scripts/cleaner.py" --doc-sync          # 实时同步 README / 作品介绍页
python3 "<SKILL_DIR>/scripts/cleaner.py" --push              # git add -A / commit / push 双端
python3 "<SKILL_DIR>/scripts/cleaner.py" --watch             # 后台常驻（600s/轮）
```

## 归档命名规范

归档文件统一改名 `[tag]_[YYYYMMDD]_原名.ext`，tag 自动推断：`deploy` / `log` / `debug` / `db-backup` / `scratch` / `utility` / `report` / `config` / `screenshot` / `design` / `archive` / `misc`。

## 安全边界

- 白名单：`calendar_backend/**/__pycache__`、`*.pyc`、`crash.log`/`patrol_report.log` 超 5MB 时轮转
- 禁止：删除 `calendar.db`、`user_memory`、源码、用户截图/录屏、训练数据
- 推送：`git add -A` 包含删除，commit 带 `+a ~m -d Rr` 摘要，push 失败如实报告
- Gitee：`gitee` remote 已改为 SSH（`git@gitee.com:jun-longze/shengxing-desktop.git`，密钥 `~/.ssh/id_ed25519`）；2026-12-24 起不再使用 OAuth token，本地 `.git/config` 无明文凭据
- 自动推送：Windows 计划任务 `ShengXingCleanerPush` 每天 09:00 跑 `--doc-sync --push`（pythonw 无窗口；错过时间开机补跑）

## 知识库

共享知识库 `team_knowledge_base.md`，日志写入 `%APPDATA%\声行\cleaner_report.log`。

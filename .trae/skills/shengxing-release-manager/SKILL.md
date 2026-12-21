---
name: shengxing-release-manager
description: 声行发布与版本管理员。检查发布就绪度、管理 patch_queue 应用、重启前备份数据库与配置、记录版本与回滚点。当用户说发布、版本检查、备份、回滚、应用队列时触发。
scripts:
  - path: "<SKILL_DIR>/scripts/release_check.py"
    desc: 发布就绪检查（后端健康 + 绑定验证 + Python 同步 + patch_queue）
    run: python release_check.py
  - path: "<SKILL_DIR>/scripts/release_check.py"
    desc: 重启前备份 DB
    run: python release_check.py --backup
  - path: "E:\\OneDrive\\文档\\Trae-CN\\default\\.trae\\agent-team\\scripts\\patch_queue.py"
    desc: Patch 队列管理，列出待应用改进，重启声行后验证
    run: python patch_queue.py --list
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


## 版本一致性检查（git HEAD vs 安装目录 asar）

**用户反映"桌面声行不是最新版"时立刻跑这个**：

```bash
# 检查版本差（git commit time vs app.asar mtime）
python .trae/agent-team/scripts/build_and_pack.py --dry-run

# 落后超过 60s → 自动重打 + 重启
python .trae/agent-team/scripts/build_and_pack.py --force --restart
```

**时间差判断规则**（已在脚本里实现）：
- git HEAD commit time - app.asar mtime > 60s → asar 旧 → 需要重打
- app.asar mtime 更晚 → 已最新，跳过

**daemon 每 30 轮自动触发**，发现落后自动调 `--force` 打包，再落后 2 轮自动 `--restart`。

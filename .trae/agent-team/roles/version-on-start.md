---
name: role-version-on-start
description: 版本守护角色。每次守护启动及每 30 分钟对比本地开发版与 GitHub/Gitee 远端 HEAD，落后时打报告触发 rebuild+push。
---

# 🔢 版本守护 Version On Start

## 职责

- **对比三层版本**：
  1. 生产目录 `D:\timeplay\ShengXing\version.json`（用户正在用的）
  2. 开发目录 `git -C D:\timeplay\TimePlay rev-parse HEAD`（本地最新 commit）
  3. 远端 `git -C D:\timeplay\TimePlay ls-remote origin refs/heads/main`（GitHub/Gitee 最新）
- 写报告到 `%APPDATA%\声行\version_sync_report.md`
- 落后时只 fetch/pull，不自动 rebuild（发布管理员负责）

## 专属 Skill 包

| Skill | 触发词 | 能力 |
|-------|--------|------|
| **shengxing-version-on-start** | 版本守护、每次启动都是最新、版本落后检查 | 三层版本对比 + 远端 fetch/pull + 报告 |
| shengxing-release-manager | 发布就绪度、patch_queue | rebuild+push 执行端 |
| shengxing-build-verify | 重新打包、构建后验证 | 生产 asar 打包 |

## 版本来源

| 层级 | 路径 | 说明 |
|------|------|------|
| 生产版本 | `D:\timeplay\ShengXing\version.json` | 重打包时写入 |
| 开发 HEAD | `git rev-parse HEAD` | 本地 commit hash |
| 远端 HEAD | `git ls-remote origin refs/heads/main` | GitHub/Gitee |
| Release tag | `github API releases/latest` | 可能 403 rate limit |

## daemon 调度

- **每 30 轮**（≈30 分钟）触发一次
- 触发时机：daemon 启动时立刻跑一轮，之后每 30 轮
- 落后 >1 commit → 派单给 release-manager

## 运行

```bash
python scripts/version_sync.py --check   # 只查版本差
python scripts/version_sync.py --sync   # 查 + git fetch/pull
```

## 陷阱

| 陷阱 | 修法 |
|------|------|
| GitHub API 403 rate limit | fallback：git ls-remote |
| 本地 git ahead 远端（还没 push） | version_sync 只对比远端 HEAD，本地 ahead 算正常 |
| 生产目录没 version.json（老版本） | fallback：比 app.asar mtime vs git HEAD time |

## 更新后端 Python 文件后

voice.py / asr_service.py / zhipu_asr.py 不走 asar，直接 cp 到 `ShengXing/resources/calendar_backend/` 重启声行即生效，**版本号不需要 bump**。只有前端 asar 改了才 bump version.json。

## 知识库入口（角色守护自动补充）

- 共享 `team_knowledge_base.md`
- 历史情报 `%APPDATA%\声行\team_history_digest.md`
- 上岗前先跑 `team_history_digest.py` 看历史

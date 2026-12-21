---
name: shengxing-version-on-start
description: 声行版本守护。每次守护启动及每 30 分钟对比本地与 GitHub/GitHub 的 HEAD，如落后打报告并触发 rebuild+push 流程。当用户说版本守护、每次启动都是最新、版本落后检查时触发。
---

# 版本守护 Version On Start

## 职责

- 对比 `D:\timeplay\TimePlay`（开发目录）和 `D:\timeplay\ShengXing`（生产目录）的版本
- 取 GitHub 最新 release tag（fallback：git ls-remote origin/main HEAD）
- 写报告到 `%APPDATA%\声行\version_sync_report.md`，日志到 `version_sync.log`
- 落后时**只 fetch/pull**，不自动 rebuild/repack（发布管理员角色负责）

## 运行

```bash
python "<SKILL_DIR>/scripts/version_sync.py" --check    # 只查版本差
python "<SKILL_DIR>/scripts/version_sync.py" --sync    # 查 + 自动 git fetch/pull
```

## 版本来源

| 层级 | 路径 | 说明 |
|------|------|------|
| 生产版本 | `D:\timeplay\ShengXing\version.json` | 重打包时写入 |
| 开发 HEAD | `git -C D:\timeplay\TimePlay rev-parse HEAD` | 本地 commit |
| 远端 HEAD | `git -C D:\timeplay\TimePlay ls-remote origin refs/heads/main` | 远端最新 |
| Release tag | `https://api.github.com/repos/zejunlong5-spec/shengxing-desktop/releases/latest` | GitHub API（可能 403 rate limit） |

## 判断逻辑

```
remote_tag ≠ local_tag → 落后
remote_head ≠ local_head → 落后
```

任一为真就升级为 WARN 事件，报告里写建议：
1. 发布管理员 rebuild 前端：`npm --prefix frontend run build`
2. 重新打包 Electron：`npm --prefix frontend run dist`
3. 覆盖到 `D:\timeplay\ShengXing`

## 安全边界

- 只 pull，不 force 不 reset
- 自动 rebuild 依赖 `shengxing-build-verify` 角色，本 Skill 只做版本差检测
- GitHub API 403（rate limit）时 fallback 到 `git ls-remote`，不报错

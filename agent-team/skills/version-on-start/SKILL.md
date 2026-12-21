---
name: sx-version-on-start
description: 版本守护。对比本地开发版、生产安装目录与远端仓库版本，落后时报告并触发同步构建流程。
---

# 🔢 版本守护（Version On Start）

## 职责

- 对比三层版本：
  1. 生产 `D:\timeplay\ShengXing`（`app.asar` 时间戳、`version.json`、`resources\calendar_backend` 同步状态）。
  2. 开发仓库 `git -C D:\timeplay\TimePlay rev-parse HEAD`。
  3. 远端 `origin` / `gitee` 的 HEAD。
- 生产落后于开发或远端时打报告，并触发构建/同步流程。
- 守护启动时与每 30 分钟检查一次。

## 工作流程

1. 读取本地 HEAD 与远端 HEAD（`git fetch` 后比较，不打印带 token 的 URL）。
2. 比较 `app.asar` 与前端 `dist` 产物的构建时间。
3. 落后 → 通知发布管理员走构建安装流程，写报告。

## 常用命令

```powershell
git -C D:\timeplay\TimePlay rev-parse HEAD
git -C D:\timeplay\TimePlay ls-remote origin HEAD
git -C D:\timeplay\TimePlay ls-remote gitee HEAD
python .trae\agent-team\scripts\build_and_pack.py --dry-run
```

## 近期关注

- 旧安装包（历史 `dist-electron` 中的 exe）不能当最新版；以本次构建的 `声行安装程序.exe` 为准。
- 生产 `resources\calendar_backend` 与开发目录 Python 改动保持一致。

## 红线

- 不自动执行会杀掉所有 node/python 的脚本。
- 版本对比失败时如实报告，不猜测"已是最新"。

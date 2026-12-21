# 声行 AgentTeam 共享知识库

> 全体角色共用。详细 Bug 速查见 `../skills/shengxing-knowledge-base/SKILL.md`。
> 本文件 = 团队情报总入口；各角色文件在 `roles/`。

## 核心事实（防踩坑）

| 项 | 事实 |
|----|------|
| Python 生产目录 | `D:\timeplay\ShengXing\resources\calendar_backend\`（不在 asar 里） |
| 开发目录 | `D:\timeplay\TimePlay\calendar_backend\` |
| 生产 DB | `%APPDATA%\声行\calendar.db` |
| crash.log | `%APPDATA%\声行\crash.log`（UTC，比北京时间少 8h） |
| 巡警日志 | `%APPDATA%\声行\patrol_report.log` |
| GitHub 推荐 | `%APPDATA%\声行\github_recommendations.json` |
| Patch 队列 | `.trae/agent-team/patch_queue/pending.json` |
| 后端 API | `http://localhost:8000`（`/api/health` 可探活） |
| 远端仓库 | GitHub `zejunlong5-spec/shengxing-desktop` + Gitee `jun-longze/shengxing-desktop` 双端已配置 |

## 铁律

1. 改 Python 必须同步到 ShengXing 并重启**声行软件**才生效（不是重启电脑）
2. 重启前必须杀干净 python/声行 进程 + 清 SingletonLock
3. 后台巡检只读，不杀进程、不重启、不改 DB
4. 改进先入 patch_queue，下次声行重启生效
5. 不夸大：无本地微调生产链路、不虚构表/接口
6. 清理师只清白名单缓存，不碰数据库/用户数据
7. AI 训练师不在生产进程里实时改权重；在线优化走 patch_queue，离线蒸馏走 shengxing-distill-route
8. 推送失败如实报告；`cleaner.py --push` 同时推 GitHub 与 Gitee（`git add -A` 含删除）

## 角色名册（15 个）

| 角色 | 角色文件 | 专属 Skill |
|------|---------|-----------|
| 🏗️ 架构师 | `roles/architect.md` | db-integrity / python-sync / runtime-check / cn-path-deploy |
| 💻 后端 | `roles/backend.md` | query-train / query-flight / schedule / memory-integrity / asr-diagnose / integrate-api-key |
| 🎨 前端 | `roles/frontend.md` | build-verify / asr-diagnose |
| 🧪 QA | `roles/qa.md` | rebuild-smoke-test / build-verify / 各专项测试 |
| 🔍 审校 | `roles/review.md` | crash-triage / knowledge-base |
| 🚀 优化师 | `roles/optimizer.md` | watchdog / distill-route |
| 🧹 清理师 | `roles/cleaner.md` | cleaner / watchdog |
| 🧠 AI 训练师 | `roles/ai-trainer.md` | ai-trainer / distill-route |
| 🧩 记忆训练师 | `roles/memory-trainer.md` | memory-trainer / memory-integrity |
| 📋 团队经理 | `roles/manager.md` | team-manager / runtime-check / watchdog |
| 🎙️ 语音体验官 | `roles/voice.md` | voice-check / asr-diagnose |
| 🔐 安全审计师 | `roles/security.md` | security-audit / integrate-api-key |
| 📦 发布管理员 | `roles/release.md` | release-manager / rebuild-smoke-test |
| 📚 文档管理员 | `roles/docs-curator.md` | docs-curator / knowledge-base |
| 🎯 调度中心 | `COORDINATOR.md` | 路由派活 |

## 历史复盘（全员必做，不要从现在才开始）

1. 跑 `team_history_digest.py` 生成并阅读 `%APPDATA%\声行\team_history_digest.md`
2. 历史对话在 `calendar.db` 的 `chat_sessions` / `chat_messages`（141 条用户消息、71 个会话）
3. 历史测试在 `calendar_backend\tests`，训练日志在 `training\*.log`
4. 历史报告见下方「共享情报」
5. 记忆训练大师：`memory_trainer.py --apply` 已从全量历史挖掘，记忆从 5 条增至 7 条

## 共享情报（全员可读）

- 巡警日志 `%APPDATA%\声行\patrol_report.log`
- 清理报告 `%APPDATA%\声行\cleaner_report.log`
- AI 训练报告 `%APPDATA%\声行\ai_trainer_report.md`
- 记忆训练报告 `%APPDATA%\声行\memory_trainer_report.md`
- 经理看板 `%APPDATA%\声行\team_status.md`
- GitHub 推荐 `%APPDATA%\声行\github_recommendations.json`
- 语音报告 `%APPDATA%\声行\voice_report.md`
- 安全报告 `%APPDATA%\声行\security_report.md`
- 发布报告 `%APPDATA%\声行\release_report.md`
- 文档报告 `%APPDATA%\声行\docs_report.md`
- 角色守护报告 `%APPDATA%\声行\role_guardian_report.md`（日志 `role_guardian.log`）
- 实时协作状态 `%APPDATA%\声行\team_live_status.md` / `.json`
- 派单事件流 `%APPDATA%\声行\team_events.jsonl`，角色收件箱 `%APPDATA%\声行\role_inbox\`
- 守护进程日志 `%APPDATA%\声行\team_daemon.log`
- 历史摘要 `%APPDATA%\声行\team_history_digest.md`
- Patch 队列 `.trae/agent-team/patch_queue/pending.json`

## 常用命令速查

```powershell
# 绑定验证（56 项）
python "E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\verify_team.py"
# 经理看板 / 角色守护（实时观察 + 自动补知识库入口）
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-team-manager\scripts\team_status.py"
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-team-manager\scripts\role_guardian.py" --fix
# 实时协作守护（每 60s 一轮）
python "E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\team_daemon.py" --status
python "E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\team_daemon.py" --once
python "E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\team_daemon.py" --daemon
# 清理师扫描 / 清理 / 推送 / 后台监测
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-cleaner\scripts\cleaner.py" --scan
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-cleaner\scripts\cleaner.py" --clean
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-cleaner\scripts\cleaner.py" --push
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-cleaner\scripts\cleaner.py" --watch
# AI 训练师体检 / 生成样本
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-ai-trainer\scripts\trainer_status.py" --build
# 记忆训练大师审计 / 写入候选
python "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-memory-trainer\scripts\memory_trainer.py"
```

## 待办 / 已完成（2026-12-21 更新）

- [x] 记忆训练大师全量历史挖掘：`memory_trainer.py --apply` 已扫描 141 条历史用户消息，记忆 5→7 条（新增 frequent_start=武汉工程大学武昌校区南门、hangout=江汉路步行街；清理测试残留 长沙833/测试427）
- [x] 全员历史复盘：`team_history_digest.py` 已生成 `%APPDATA%\声行\team_history_digest.md`，所有角色上岗前必读
- [x] 安全修复：`fliggy_client.py` 硬编码密钥迁到 `.env`（开发+生产），取消跟踪 `calendar.db.bak`/`identifier.sqlite`，`.gitignore` 加 `*.db.bak`（旧 key 仍在 git 历史，建议轮换）
- [x] patch_queue 清空（旧测试项已完成）
- [x] 实时协作守护：`team_daemon.py` 已常驻（60s/轮），并写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ShengXingTeamDaemon`（pythonw 全路径）登录自启
- [x] 清理师自动任务：每 10 轮安全清理、每 30 轮整理目录+自动推送（已实测推 GitHub 成功，Gitee 未配置跳过）；声行未运行时照常执行
- [x] 全角色实时化：后端探测 10min、前端探测+QA 回归 30min、优化师巡检 60min、GitHub 侦察 6h、火车/机票/记忆 E2E 12h（记忆测试快照恢复），无按需角色；声行未运行时后端类自动 IDLE 跳过
- [ ] 开机自启（旧 patrol 单独脚本）：`install_autostart.py` 需用户手动运行或管理员权限安装；现已由 team_daemon 统一接管巡检
- [x] Gitee remote 已配置（oauth2 token 仅存本地 `.git/config`），`cleaner.py --push` 双端推送已验证
- [x] 文档实时同步：`doc_sync.py` 已接入守护进程（每 30 轮），自动更新 README 与作品介绍页的 AgentTeam 区块
- [ ] 语音 `recognize` 失败样本集中在 12-11~12-13（intent 全为空），近期无新指标；下次语音测试后再看
- [ ] 文档夸大用语 18 处命中多为旧稿/改稿输入；项目 README 命中是免责声明（"不是完整无障碍读屏器"），属误报

<!-- ROLE_GUARDIAN:BEGIN -->
## 角色守护快照（2026-12-21 17:14:06）

- 角色数: 15，Skill 数: 33
- 发现问题: 10 项
  - Skill shengxing-frontend-check 缺少 SKILL.md
  - 角色 computer-function-check.md 缺少 frontmatter
  - Skill shengxing-atomic-split 未绑定任何角色
  - Skill shengxing-computer-function-check 未绑定任何角色
  - Skill shengxing-dev-restart 未绑定任何角色
  - Skill shengxing-git-grouped-commit 未绑定任何角色
  - Skill shengxing-live-runtime-sync 未绑定任何角色
  - Skill shengxing-popup-silent-guard 未绑定任何角色
  - Skill shengxing-version-on-start 未绑定任何角色
  - Skill shengxing-wording-sync 未绑定任何角色
<!-- ROLE_GUARDIAN:END -->

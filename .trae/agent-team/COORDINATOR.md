---
name: agent-team-coordinator
description: 声行 AgentTeam 调度中心。当用户说团队、AgentTeam、调度、派活、谁来做时触发。根据任务类型派给对应角色执行。
---

# AgentTeam 调度中心

声行项目的多角色协作体系，共 15 个角色，各自有专属 Skill 包和共享知识库入口。

## 角色分工

```
                    ┌────────────────────┐
                    │ 🎯 团队助理 / 经理  │ ← 调度 + 监督
                    │ Coordinator/Manager│
                    └─────────┬──────────┘
       ┌──────────────┬───────┴────────┬──────────────┐
       │              │                │              │
  ┌────┴────┐   ┌─────┴────┐    ┌──────┴─────┐  ┌─────┴──────┐
  │🏗️ 架构师 │   │ 💻 后端   │    │ 🎨 前端     │  │ 🧪 测试 QA │
  └────┬────┘   └─────┬────┘    └──────┬─────┘  └─────┬──────┘
       │              │                │              │
  ┌────┴────┐   ┌─────┴────┐    ┌──────┴─────┐  ┌─────┴──────┐
  │🔍 质量审校│   │🚀 优化师  │    │🧹 后台清理师│  │🌐 GitHub   │
  └─────────┘   └──────────┘    └────────────┘  │  侦察兵     │
  ┌───────────┐ ┌────────────┐  ┌────────────┐  └────────────┘
  │🧠 AI训练师 │ │🧩 记忆训练师│  │📋 团队经理  │
  └───────────┘ └────────────┘  └────────────┘
```

## 角色名册（11 个角色）

| 角色 | 角色文件 | 核心 Skill |
|------|---------|-----------|
| 🏗️ 架构师 | `roles/architect.md` | db-integrity / python-sync / runtime-check / cn-path-deploy |
| 💻 后端开发 | `roles/backend.md` | query-train / query-flight / schedule / memory-integrity / asr-diagnose / integrate-api-key |
| 🎨 前端开发 | `roles/frontend.md` | build-verify / asr-diagnose |
| 🧪 测试工程师 | `roles/qa.md` | rebuild-smoke-test / build-verify / 各专项测试 |
| 🔍 质量审校 | `roles/review.md` | crash-triage / knowledge-base |
| 🚀 优化师 | `roles/optimizer.md` | watchdog / distill-route |
| 🧹 后台清理师 | `roles/cleaner.md` | cleaner / watchdog |
| 🧠 AI 训练师 | `roles/ai-trainer.md` | ai-trainer / distill-route |
| 🧩 记忆训练大师 | `roles/memory-trainer.md` | memory-trainer / memory-integrity |
| 📋 团队经理 | `roles/manager.md` | team-manager / runtime-check / watchdog |
| 🎙️ 语音体验官 | `roles/voice.md` | voice-check / asr-diagnose |
| 🔐 安全审计师 | `roles/security.md` | security-audit / integrate-api-key |
| 📦 发布管理员 | `roles/release.md` | release-manager / rebuild-smoke-test |
| 📚 文档管理员 | `roles/docs-curator.md` | docs-curator / knowledge-base |
| 🎯 调度中心 | `COORDINATOR.md` | 按路由派活 |

## 调度逻辑

| 用户说 | 派给 | 执行的 Skill |
|--------|------|-------------|
| 「测火车」「订票」 | 后端开发 | shengxing-query-train |
| 「测机票」 | 后端开发 | shengxing-query-flight |
| 「测日程」 | 后端开发 | shengxing-schedule |
| 「测记忆」 | 后端开发 | shengxing-memory-integrity |
| 「DB 体检」「数据库」 | 架构师 | shengxing-db-integrity |
| 「跑体检」「runtest」 | 架构师 | shengxing-runtime-check |
| 「崩了」「查 crash」 | 质量审校 | shengxing-crash-triage |
| 「重打验证」 | 测试工程师 | shengxing-rebuild-smoke-test |
| 「同步 Python」 | 架构师 | shengxing-python-sync |
| 「后台巡警」 | 优化师 | shengxing-watchdog |
| 「优化建议」「新方案」 | 优化师 | (看 patch_queue) |
| 「GitHub 项目」 | GitHub 侦察兵 | github_scout.py |
| 「常见问题」「修法速查」 | 质量审校 | shengxing-knowledge-base |
| 「前端打包」「重新打包」 | 前端开发 | shengxing-build-verify |
| 「构建后验证」「演练 watchdog」 | 测试工程师 | shengxing-build-verify |
| 「中文路径」「WMI 启动失败」 | 架构师 | shengxing-cn-path-deploy |
| 「识别差」「幻听」「漏字」 | 后端开发 / 前端开发 | shengxing-asr-diagnose |
| 「接 key」「配置 provider」 | 后端开发 | integrate-api-key |
| 「蒸馏」「本地路由」「TDR」 | 优化师 / AI训练师 | shengxing-distill-route |
| 「清理」「清垃圾」「整理文件夹」 | 后台清理师 | shengxing-cleaner |
| 「推送」「更新文档」 | 后台清理师 | shengxing-cleaner --push |
| 「训练模型」「让小伴更聪明」 | AI训练师 | shengxing-ai-trainer |
| 「训练记忆」「让小伴记住」 | 记忆训练大师 | shengxing-memory-trainer |
| 「团队状态」「经理」「监督」 | 团队经理 | shengxing-team-manager |
| 「语音体检」「测语音」「语音卡顿」 | 语音体验官 | shengxing-voice-check |
| 「安全审计」「密钥泄漏」「隐私检查」 | 安全审计师 | shengxing-security-audit |
| 「发布」「版本检查」「备份」「回滚」 | 发布管理员 | shengxing-release-manager |
| 「文档检查」「介绍页」「知识库校对」 | 文档管理员 | shengxing-docs-curator |
| 「监测角色」「角色维护」「更新 skill」「更新知识库」 | 团队经理 | shengxing-team-manager / role_guardian.py --fix |

## 全量 Skill 绑定矩阵（21 个 Skill）

| Skill | 架构 | 后端 | 前端 | QA | 审校 | 优化 | 清理 | AI训 | 记忆训 | 经理 |
|-------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| shengxing-db-integrity | ✅ | | | | | | | | | |
| shengxing-python-sync | ✅ | | | | | | | | | |
| shengxing-runtime-check | ✅ | | | | | | | | | ✅ |
| shengxing-cn-path-deploy | ✅ | | | | | | | | | |
| shengxing-query-train | | ✅ | | ✅ | | | | | | |
| shengxing-query-flight | | ✅ | | ✅ | | | | | | |
| shengxing-schedule | | ✅ | | ✅ | | | | | | |
| shengxing-memory-integrity | | ✅ | | ✅ | | | | | ✅ | |
| shengxing-asr-diagnose | | ✅ | ✅ | | | | | | | |
| integrate-api-key | | ✅ | | | | | | | | |
| shengxing-build-verify | | | ✅ | ✅ | | | | | | |
| shengxing-rebuild-smoke-test | | | | ✅ | | | | | | |
| shengxing-crash-triage | | | | | ✅ | | | | | |
| shengxing-knowledge-base | 共享 | 共享 | 共享 | 共享 | ✅ | 共享 | 共享 | 共享 | 共享 | 共享 |
| shengxing-watchdog | | | | | | ✅ | ✅ | | | ✅ |
| shengxing-distill-route | | | | | | ✅ | | ✅ | | |
| shengxing-cleaner | | | | | | | ✅ | | | |
| shengxing-ai-trainer | | | | | | | | ✅ | | |
| shengxing-memory-trainer | | | | | | | | | ✅ | |
| shengxing-team-manager | | | | | | | | | | ✅ |
| desktop-shortcut-icon-fix | 系统工具类，不绑定声行角色 | | | | | | | | | |

### 新增角色绑定（4 个）

| Skill | 语音体验官 | 安全审计师 | 发布管理员 | 文档管理员 |
|-------|:---:|:---:|:---:|:---:|
| shengxing-voice-check | ✅ | | | |
| shengxing-asr-diagnose | ✅ | | | |
| shengxing-security-audit | | ✅ | | |
| integrate-api-key | | ✅ | | |
| shengxing-release-manager | | | ✅ | |
| shengxing-rebuild-smoke-test | | | ✅ | |
| shengxing-docs-curator | | | | ✅ |
| shengxing-knowledge-base | 共享 | 共享 | 共享 | ✅ |

## 知识库共享

所有角色共用同一份情报：
- `team_knowledge_base.md` — 核心事实、铁律、共享情报索引
- `../skills/shengxing-knowledge-base/SKILL.md` — 症状→根因→修法速查
- `%APPDATA%\声行\patrol_report.log` — 巡警日志
- `%APPDATA%\声行\cleaner_report.log` — 清理师日志
- `%APPDATA%\声行\ai_trainer_report.md` — AI 训练报告
- `%APPDATA%\声行\memory_trainer_report.md` — 记忆训练报告
- `%APPDATA%\声行\team_status.md` — 团队经理看板
- `%APPDATA%\声行\github_recommendations.json` — GitHub 侦察结果
- `%APPDATA%\声行\voice_report.md` — 语音体验报告
- `%APPDATA%\声行\security_report.md` — 安全审计报告
- `%APPDATA%\声行\release_report.md` — 发布报告
- `%APPDATA%\声行\docs_report.md` — 文档审计报告
- `patch_queue/` — 待应用的改进（**声行软件重启**后生效，非电脑重启）

## 当前待办 / 待配置

- ✅ Gitee 已配置：`gitee` remote → `https://oauth2:<token>@gitee.com/jun-longze/shengxing-desktop.git`（token 只存本地 `.git/config`），`cleaner.py --push` 双端推送
- ✅ 文档实时同步：`doc_sync.py` 每 30 轮自动把角色数/Skill 数/守护轮次写进 README 与 `ProjectIntro.vue`

## 历史复盘（所有角色上岗前必做）

**不允许从现在才开始**——每个角色先看历史，再干活：

1. 跑 `python .trae/agent-team/scripts/team_history_digest.py`，读 `%APPDATA%\声行\team_history_digest.md`
2. 翻历史对话（`chat_sessions` / `chat_messages`）、历史测试（`calendar_backend\tests`）、训练日志（`training\*.log`）
3. 读已有报告（巡警/清理/AI 训练/记忆训练/语音/安全/发布/文档）
4. 记忆训练大师：`memory_trainer.py` 已改为**全量历史挖掘**，不只是新消息

## 实时协作守护（team_daemon.py）

`team_daemon.py` 是真正的后台常驻编排器，默认每 60 秒一轮：

| 周期 | 动作 |
|------|------|
| 每 1 轮（60s） | 经理检查声行/后端状态，写实时状态 `team_live_status.md/json` |
| 每 5 轮（5min） | 巡警 `patrol.py --once`（后端/同步/DB/crash），异常派单 |
| 每 10 轮（10min） | 清理师安全清理（`cleaner.py --clean`）+ 后端探测 `backend_probe.py` |
| 每 15 轮（15min） | 角色守护 `role_guardian.py --fix`（自动补知识库入口/刷新快照） |
| 每 30 轮（30min） | 清理师整理目录 + 文档同步 `doc_sync.py` + 双端推送；前端探测 `frontend_probe.py` + QA 回归 `qa_probe.py` |
| 每 60 轮（60min） | 语音/安全/发布/文档/AI训练/记忆训练/经理看板/优化师巡检 |
| 每 360 轮（6h） | 优化师 GitHub 侦察 `optimizer_probe.py --scout` |
| 每 720 轮（12h） | 火车/机票/记忆 E2E（`memory_test_safe.py` 自动快照恢复） |

- **不靠用户触发**：守护进程常驻（已写 `HKCU\...\Run\ShengXingTeamDaemon`，登录即启动）
- **声行未运行时**：清理/整理/推送/角色守护/离线体检照常执行；只有"声行在跑但后端不可用"才派单告警

- 异常自动写入 `role_inbox/<角色>.jsonl` 派单，事件流 `team_events.jsonl`
- 启动/停止/状态：
  ```powershell
  python .trae\agent-team\scripts\team_daemon.py --daemon
  python .trae\agent-team\scripts\team_daemon.py --status
  python .trae\agent-team\scripts\team_daemon.py --stop
  ```
- 开机自启：`python .trae\agent-team\scripts\install_team_autostart.py --install`
- 日志：`%APPDATA%\声行\team_daemon.log`

## 调度原则

1. **先路由到正确角色**，不要自己什么都做
2. **每个角色只调自己的 Skill**
3. **不影响正常运行**——后台巡检只读、改进进 patch_queue 等待声行重启
4. **崩溃了先质量审校定位**，再架构师/后端修
5. **经理负责监督**：跑 `verify_team.py` + 看板，发现偷懒/缺报告就派活

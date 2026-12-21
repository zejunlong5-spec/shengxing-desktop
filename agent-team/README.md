# 声行 AgentTeam 工作目录

这里是声行 AgentTeam 在**仓库内**的真实工作区：每个角色的 Skill 与团队知识库都以文件形式存在，
随代码一起版本管理，不依赖任何 IDE 的私有目录。

```
agent-team/
├── README.md                     ← 本文件：目录总览 + 角色分工大表
├── skills/
│   ├── manager/SKILL.md          ← 团队经理
│   ├── architect/SKILL.md        ← 架构师
│   ├── backend/SKILL.md          ← 后端开发
│   ├── frontend/SKILL.md         ← 前端开发
│   ├── qa/SKILL.md               ← 测试工程师
│   ├── review/SKILL.md           ← 质量审校
│   ├── optimizer/SKILL.md        ← 优化师
│   ├── cleaner/SKILL.md          ← 后台清理师
│   ├── ai-trainer/SKILL.md       ← AI 训练师
│   ├── memory-trainer/SKILL.md   ← 记忆训练大师
│   ├── voice/SKILL.md            ← 语音体验官
│   ├── security/SKILL.md         ← 安全审计师
│   ├── release/SKILL.md          ← 发布管理员
│   ├── docs-curator/SKILL.md     ← 文档管理员
│   ├── watchdog/SKILL.md         ← 后台巡警
│   ├── popup-silent-guard/SKILL.md ← 弹窗盯哨
│   ├── computer-function-check/SKILL.md ← 功能验证师
│   └── version-on-start/SKILL.md ← 版本守护
└── knowledge-base/
    ├── README.md                 ← 知识库索引与使用方式
    ├── 01-architecture.md        ← 架构与关键路径
    ├── 02-recent-changes.md      ← 2026-12 近期改动清单
    ├── 03-bugs-and-fixes.md      ← 踩坑记录：症状 → 根因 → 修法
    ├── 04-testing-and-ops.md     ← 测试、构建、发布、弹窗治理手册
    └── 05-limits-and-roadmap.md  ← 能力边界（诚实声明）与后续方向
```

> 与 `.trae/agent-team/` 的关系：`.trae/agent-team/` 是调度器、守护脚本和角色运行配置的所在地；
> 本目录是**可读、可评审、随仓库分发**的角色 Skill 与知识库正文。两者角色名一一对应。

## 角色分工大表

| 角色 | 核心职责 | Skill 文件 | 主要脚本 / 入口 | 产出物 |
|------|---------|-----------|----------------|--------|
| 📋 团队经理 | 调度、监督在岗、汇总看板、追责未完成项 | [skills/manager/SKILL.md](skills/manager/SKILL.md) | `.trae/agent-team/scripts/team_daemon.py`、`verify_team.py`、`shengxing-team-manager/scripts/team_status.py` | `%APPDATA%\声行\team_status.md`、`team_live_status.json` |
| 🏗️ 架构师 | DB 完整性、Python 同步、运行时体检、后端入口与端口 | [skills/architect/SKILL.md](skills/architect/SKILL.md) | `shengxing-db-integrity`、`shengxing-python-sync`、`shengxing-runtime-check` | 体检结论、同步清单 |
| 💻 后端开发 | 日程/火车/机票/记忆/工作流/工具调用等后端能力 | [skills/backend/SKILL.md](skills/backend/SKILL.md) | `calendar_backend/routes/*`、`agent/tools.py`、`agent/memory.py`、`tests/` | 后端代码 + pytest 结果 |
| 🎨 前端开发 | Vue 界面、Electron 主进程、桌宠、语音采集链路 | [skills/frontend/SKILL.md](skills/frontend/SKILL.md) | `frontend/src/**`、`frontend/electron/**`、`npm run build` | `frontend/dist`、asar、安装包 |
| 🧪 测试工程师 | 全功能冒烟、端到端回归、发布前门禁 | [skills/qa/SKILL.md](skills/qa/SKILL.md) | `npm test`、`npm run test:electron`、`pytest`、`shengxing-rebuild-smoke-test` | 测试报告、失败清单 |
| 🔍 质量审校 | crash.log 解读、根因定位、Bug 知识库维护 | [skills/review/SKILL.md](skills/review/SKILL.md) | `shengxing-crash-triage`、`shengxing-knowledge-base` | 根因结论、知识库条目 |
| 🚀 优化师 | 巡警策略、GitHub 开源侦察、Patch 队列 | [skills/optimizer/SKILL.md](skills/optimizer/SKILL.md) | `optimizer_probe.py`、`github_scout.py`、`patch_queue.py` | `github_recommendations.json`、`patch_queue/` |
| 🧹 后台清理师 | 安全清理缓存垃圾、整理目录、更新文档与介绍页、推送双远端 | [skills/cleaner/SKILL.md](skills/cleaner/SKILL.md) | `shengxing-cleaner/scripts/cleaner.py`、`doc_sync.py` | `cleaner_report.log`、提交与推送记录 |
| 🧠 AI 训练师 | 对话数据采集、效果评估、提示词/规则优化、离线蒸馏 | [skills/ai-trainer/SKILL.md](skills/ai-trainer/SKILL.md) | `shengxing-ai-trainer/scripts/trainer_status.py`、`shengxing-distill-route` | `ai_trainer_report.md`、训练集 |
| 🧩 记忆训练大师 | 记忆审计、历史挖掘、召回评估、提取规则优化 | [skills/memory-trainer/SKILL.md](skills/memory-trainer/SKILL.md) | `shengxing-memory-trainer/scripts/memory_trainer.py` | `memory_trainer_report.md` |
| 🎙️ 语音体验官 | ASR/TTS 路由、流式语音、延迟与成功率、音频设备 | [skills/voice/SKILL.md](skills/voice/SKILL.md) | `shengxing-voice-check/scripts/voice_check.py`、`routes/voice.py`、`funasr_streaming.py` | `voice_report.md` |
| 🔐 安全审计师 | 密钥泄漏扫描、敏感文件边界、推送前检查 | [skills/security/SKILL.md](skills/security/SKILL.md) | `shengxing-security-audit/scripts/security_audit.py` | `security_report.md` |
| 📦 发布管理员 | 发布就绪检查、备份、版本与回滚点 | [skills/release/SKILL.md](skills/release/SKILL.md) | `shengxing-release-manager/scripts/release_check.py`、`version_sync.py` | `release_report.md`、备份目录 |
| 📚 文档管理员 | README/介绍页/解说稿与代码一致、去夸大 | [skills/docs-curator/SKILL.md](skills/docs-curator/SKILL.md) | `shengxing-docs-curator/scripts/docs_audit.py` | `docs_report.md`、文档更新 |
| 🐕 后台巡警 | 开机自启 + 定时只读巡检后端/DB/同步/崩溃 | [skills/watchdog/SKILL.md](skills/watchdog/SKILL.md) | `.trae/agent-team/scripts/team_daemon.py`（patrol 周期） | `patrol_report.log` |
| 🚫 弹窗盯哨 | 发现并治理控制台黑窗口，避免打扰用户 | [skills/popup-silent-guard/SKILL.md](skills/popup-silent-guard/SKILL.md) | `.trae/agent-team/scripts/popup_killer.py` | `popup_watcher_report.md` |
| ✅ 功能验证师 | 确定性端到端验证 10 大能力域、失败派单 | [skills/computer-function-check/SKILL.md](skills/computer-function-check/SKILL.md) | `shengxing-computer-function-check/scripts/feature_check.py`、`func_check_auto.py` | 功能巡检报告、派单 |
| 🔢 版本守护 | 对比本地/生产/远端版本，落后则报告并触发同步 | [skills/version-on-start/SKILL.md](skills/version-on-start/SKILL.md) | `.trae/agent-team/scripts/daemon_guard.py`、`build_and_pack.py` | 版本对比报告 |

## 协作铁律

1. 先查知识库（`knowledge-base/03-bugs-and-fixes.md`）再动手，避免重复踩坑。
2. 任何改动都要有可复现的验证命令；不能验证的改动不写进"已完成"。
3. 后端 Python 改动必须同步到 `D:\timeplay\ShengXing\resources\calendar_backend\` 并重启声行软件才生效。
4. 不夸大能力：手语与表情识别仍在测试阶段，见 `knowledge-base/05-limits-and-roadmap.md`。
5. 密钥、数据库、模型权重、用户个人数据不入库、不写进日志。

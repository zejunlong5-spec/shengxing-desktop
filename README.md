# 声行 (ShengXing)

> **面向视障者与老年人的 Windows 桌面语音日程与出行辅助系统**

一个 AI 桌宠 + 语音优先的日程/出行助手，帮助视障用户和老年用户用自然语音管理日程、查询出行、快速打开常用网站。

---

## 核心亮点

| 特性 | 说明 |
|------|------|
| 🎤 **语音优先** | 唤醒词 → 语音指令 → 确认 → 执行，全程不用手 |
| 🖥️ **桌宠常驻** | 透明 Electron 桌宠，贴边吸附，不打扰其他窗口 |
| 📅 **日程管理** | 自然语音添加/查询日程，写回本地 SQLite |
| ✈️ **实时出行** | 航班时刻表（飞猪实时 API）+ 航班状态（飞常准实时位置/延误）+ 车次余票（12306 公开接口） |
| 🤖 **Agent 工具链** | LLM 三供应商可切换（智谱/DeepSeek/通义千问），16 个工具 |
| 🧭 **剪贴板入口** | 复制文字自动唤起，无需手动打开 |
| 🛡️ **规则兜底** | 参数确认 + 写回前二次确认，防止 LLM 幻觉误操作 |
| 🧑‍🤝‍🧑 **AgentTeam 协作** | 18 个角色 × 32 个 Skill + 每 60 秒一轮后台守护，自动巡检/清理/整理/双端推送（工程保障层） |
| 🧠 **语义记忆** | 智谱 embedding + sqlite-vec 向量召回，与 FTS5 融合，依赖缺失自动降级 |
| 🎙️ **流式语音** | WebSocket 流式 ASR（FunASR 两层引擎，失败回退批处理） |

<!-- AGENT_TEAM:BEGIN（由 cleaner.py --doc-sync 自动维护，勿手改） -->
## AgentTeam 协作开发体系

声行的开发与运维由一套 **18 角色 × 32 Skill** 的 AgentTeam 实时协同体系承担，不靠人工逐项触发：

### 能力概览

| 能力 | 说明 |
|------|------|
| 18 个角色 | 经理 / 清理师 / 巡警 / 后端 / 前端 / QA / 功能验证 / 语音 / 安全 / 发布 / 文档 / AI 训练 / 记忆训练 / 优化师 / 角色守护 / architect |
| 实时守护 | `team_daemon.py` 每 60s 一轮，**pythonw.exe 零窗口**，HKCU Run 开机自启 |
| 三 auto 闭环 | daemon 每 30 轮调 `frontend_auto.py` / `architect_auto.py` / `func_check_auto.py` 读 `role_inbox/*.jsonl` 自动修复 + 写知识库 + 清派单 |
| 无弹窗保障 | 功能验证师 `check_all.cjs --dry-run` 默认跳过 open_app（7 项轻量），手动 `--force` 才真开应用 |
| 共享知识库 | `team_knowledge_base.md` 统一事实与铁律；`role_inbox/` 异常派单（role_bus.py 多进程安全追加），`team_events.jsonl` 事件流 |
| 安全边界 | 后台巡检只读、不杀进程；改进先入 `patch_queue`，声行软件重启后生效；清理师只清白名单缓存 |
| 双端同步 | 每 30min 自动 `git add -A → commit → push` 到 GitHub 与 Gitee |
| 文档同步 | 每 30min 自动把角色/Skill 数、守护轮次同步到本 README 与作品介绍页（最近同步 2026-12-23 21:38，守护第 0 轮） |

### 18 角色分工明细

| 角色 | 定位 | 具体职责 / 产出 |
|------|------|----------------|
| 经理 team_daemon | 调度总控 | 每 60s 一轮，按周期派单、写状态到 team_live_status.md / json |
| 清理师 | 整理与推送 | `--clean` 清白名单缓存 / `--organize --apply` 带 `[tag]_YYYYMMDD_` 归档 / `--doc-sync` 同步 README 与介绍页 / `--push` 双端 `git add -A → commit → push` |
| 巡警 watchdog | 只读巡检 | 每 5min 巡检后端健康 / Python 同步 / DB / crash，异常写告警日志，只读不杀进程 |
| 后端工程师 | 探测与修复 | 每 10min `backend_probe.py` 9/9 通过性探测（健康 + 4 工具 + 车站 + LLM + DB 完整性 + user_memory） |
| 前端工程师 | 静态探测 + 自动修复 | 每 30min `frontend_probe.py` 检查 dist / main-*.js / pet-*.js / electron main+preload 语法；`frontend_auto.py` 读收件箱自动修 ENCODED_APP_LAUNCH 托盘态、写 PowerShell 知识库 |
| QA 回归 | 端到端回归 | 每 30min `qa_probe.py` 6/6 通过性回归（健康 + 工具注册 + 事件 CRUD，自动删除测试事件） |
| 功能验证师 | 电脑控制 E2E | 每 30min `check_all.cjs --dry-run` 7 项轻量验证（音量/媒体/截图，不弹窗）；`--force` 手动全量 13 项（真开 6 应用） |
| 语音体验官 | 语音体检 | 每 60min 检查 ASR/TTS 成功率与延迟、音频设备错误、唤醒词日志 |
| 安全审计师 | 密钥与隐私 | 每 60min 扫描 API key 泄漏、敏感文件、Git 历史、个人记忆数据边界 |
| 发布管理员 | Patch 队列 | 每 60min 检查 patch_queue（清理师只清不改；改进先进队列，声行重启后生效）；`patch_queue.py` 自动管理 |
| 文档管理员 | 文档同步 | 每 60min 扫描 README / 介绍页与当前能力一致性；角色/Skill 事实由 doc_sync 自动同步 |
| AI 训练师 | 离线蒸馏 | 不在生产进程内训练；离线蒸馏用 shengxing-distill-route，收集对话与工具调用数据生成训练集 |
| 记忆训练师 | 记忆质量 | 每 60min 审计 user_memory 质量、挖掘新记忆候选、评估 recall 命中率 |
| 优化师 | 侦察与巡检 | 每 60min `optimizer_probe.py` 3/3 巡检（patch_queue / Git remote / training）；每 6h 加 GitHub 侦察 |
| 角色守护 | 自动修复 | 每 15min `role_guardian.py --fix` 补知识库入口、刷新快照 |
| architect 架构师 | 闭环设计 + 自动修复 | `architect_auto.py` 读收件箱自动写 DEV_COOKBOOK.md + DAEMON_SPEC.md；维护 daemon 三 auto 闭环（frontend_auto/architect_auto/func_check_auto）、pythonw.exe 无窗口、HKCU Run 开机自启规范 |

### 守护调度周期

| 触发 | 任务 |
|------|------|
| 每 1 轮（60s） | 经理刷新 team_live_status.md / json |
| 每 5 轮（5min） | 巡警 patrol.py 只读巡检 + daemon_guard.py 自愈 |
| 每 10 轮（10min） | 清理师 `--clean` 安全清理 + backend_probe.py 后端探测 |
| 每 15 轮（15min） | role_guardian.py --fix 自动修复 |
| 每 30 轮（30min） | 清理师 `--organize --apply` + `--doc-sync` + `--push` 双端；frontend_probe.py + qa_probe.py 前端/QA 回归；**check_all.cjs --dry-run 功能验证（7 项不弹窗）；frontend_auto/architect_auto/func_check_auto 三 auto 自动处理派单** |
| 每 60 轮（60min） | 语音/安全/发布/文档/AI训练/记忆训练/优化师全量巡检 |
| 每 360 轮（6h） | github_scout.py GitHub 项目侦察 |
| 每 720 轮（12h） | query_trains / query_flights / memory_test_safe.py 火车/机票/记忆端到端检查 |

AgentTeam 编排文件位于工作区 `.trae/agent-team/`（`COORDINATOR.md` / `roles/` / `scripts/`），各角色专属 Skill 在 `.trae/skills/`。
<!-- AGENT_TEAM:END -->

### 角色 Skill 与知识库（仓库内真实文件）

除了 `.trae/agent-team/` 的调度脚本与运行配置，本仓库还维护一份可评审、随代码分发的团队工作区 `agent-team/`：

- `agent-team/README.md`：目录总览 + 18 个角色的分工大表（职责 / Skill 文件 / 脚本入口 / 产出物）
- `agent-team/skills/<角色>/SKILL.md`：每个角色一份可执行 Skill（职责、流程、命令、红线）
- `agent-team/knowledge-base/`：架构与关键路径、近期改动、踩坑记录（症状→根因→修法→验证）、测试与发布手册、能力边界

### 近期主要改动（2026-12）

| 方向 | 改动要点 |
|------|---------|
| 语义记忆 | `agent/embedding.py`（智谱 embedding-3）+ `user_memory_vec` 表 + sqlite-vec 融合召回，缺失时降级 |
| 流式语音 | `routes/voice.py` 新增 `/api/voice/ws-stream`；`funasr_streaming.py` 两层引擎；`useRecorder.js` 状态机重写 |
| 工作流 | 录制/回放独立 SQLite；向量语义检索；Agent 工具 `search_workflow` / `run_workflow` |
| 手语与训练 | 静态手势识别，演示口径 7 类左右（数字、点赞、剪刀、OK 等），**不等同于中国手语**；31 类集成模型（MLP+RF）已入库、真实摄像头复验未完成，暂不作为宣传口径；序列缓冲与采集/训练脚本 |
| 桌宠 | 事件→状态触发 `petTrigger.js`，带持续时间自动回落；新增表情贴图 |
| 稳定性 | 修复读屏润色字段读取、Windows 端口 TIME_WAIT、`.env` 加载路径、后端重启复用 |
| 弹窗治理 | 后台进程无窗口启动；`popup_killer.py` 按完整路径放行声行自身 python |
| 团队沉淀 | 18 角色 Skill 与 5 篇知识库落地 `agent-team/` |

> 细节与踩坑记录见 `agent-team/knowledge-base/`。

## 技术栈

| 层 | 技术 |
|----|------|
| 桌面壳 | Electron 26.x |
| 前端 | Vue 3 + Vite + Pinia |
| 后端 | FastAPI + Python 3.12 |
| ASR | Sherpa-onnx（本地唤醒）+ 云端回退 |
| TTS | edge-tts（XiaoxiaoNeural 女声） |
| LLM | 智谱 GLM / DeepSeek / 通义千问 |
| 数据库 | SQLite（生产库，614+ 真实语音记录） |

## 项目结构

```
TimePlay/
├── .trae/                 # 项目级 Skill 与规格
│   ├── skills/            # shengxing-* 项目 Skill
│   └── specs/             # 需求与验收规格
│
├── frontend/              # Electron + Vue 3 前端
│   ├── electron/          # 主进程 (main.cjs)
│   ├── src/
│   │   ├── components/    # Vue 组件（含 ProjectIntro 作品介绍页）
│   │   ├── pet/           # 桌宠逻辑（状态机、拖拽、吸附）
│   │   ├── agent/         # Agent chat UI
│   │   └── config/        # 配置
│   └── package.json
│
├── calendar_backend/      # FastAPI 后端
│   ├── app/
│   │   ├── routes/        # API 路由（events/agent/voice/stations/flights/...）
│   │   ├── agent/         # Agent 核心（工具链、LLM 调用）
│   │   ├── services/      # TTS/ASR/出行/新闻
│   │   └── main.py        # FastAPI 入口
│   ├── tests/             # pytest 测试（652 passed）
│   └── requirements.txt
│
└── assets/                # 桌宠 PNG（17 个状态）+ app-icon.ico
```

> AgentTeam 协作体系位于工作区 `.trae/agent-team/`（`COORDINATOR.md` / `roles/` / `scripts/team_daemon.py` 等），18 个角色与 32 个 Skill 的绑定与调度见该目录。

## 测试状态

| 测试 | 结果 |
|------|------|
| vitest 前端 | ✅ **31 文件 / 353 用例全过** |
| Electron 桌面壳 | ✅ **40 用例全过**（node --test，7 个测试文件） |
| pytest 后端 | ✅ **665 passed**（2026-12-23 全量复跑） |
| API 烟测 | ✅ **17/18 全通**（唯一失败项「新闻热点外部限流」已于 12-23 修复：智谱+中新社 RSS 混合取材，端到端复测通过） |
| 真实 LLM 回复 | ✅ 通过 |
| 真实 TTS 合成 | ✅ 通过（XiaoxiaoNeural 女声，实测 9936 bytes） |
| 实时航班时刻表 | ✅ 通过（飞猪 API，实测 10+ 条北京→上海航班带价格） |
| 实时航班状态 | ✅ 通过（飞常准 API，实测 MU5102 提前取消 + 准点率 90%） |
| Agent 自动调用航班工具 | ✅ 通过（LLM 听语音指令 → 自动调 flights/search → 返回真实航班） |
| Watchdog 长稳 | ✅ **360+ 心跳 · 0 崩溃** |
| Crash log | ✅ **近 500 行 exception=0, gpu_crash=0** |
| voice_metrics | ✅ **614 条真人运行记录**（11 天累积） |
| 意图识别 | ✅ **有明确任务的 40 条样本全部成功** |

## 快速开始

### 开发环境

```bash
# 后端
cd calendar_backend
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev    # 开发模式
npm run dist:win  # 打包 Windows exe
```

### 生产部署

1. `npm run dist:win` 在 `build/preview/win-unpacked/` 产出完整安装包
2. 把 `win-unpacked/` 整体复制到目标目录（如 `D:\timeplay\ShengXing\`）
3. 第一次启动用 **WMI Create** 或 **explorer.exe**（脱离终端进程组，独立存活）

```powershell
[wmiclass]'Win32_Process'.Create('D:\timeplay\ShengXing\声行.exe')
```

### 密钥配置

API 密钥不在仓库里。安装后从 `%APPDATA%\声行\.env` 读取：

```ini
ZHIPU_API_KEY=xxx
DEEPSEEK_API_KEY=xxx
QWEN_API_KEY=xxx
AMAP_WEB_KEY=xxx
```

## 设计边界（诚实声明）

声行是**场景化试点**，不是完整无障碍读屏器，主要面向**老年人、视障人士，以及希望更省事地完成日常事务的人**：

- ❌ 不替代 Windows 讲述人 / VoiceOver
- ❌ 手语识别仅支持有限静态手势（演示口径 7 类左右，不等同于中国手语）；31 类集成模型已入库但真实摄像头复验未完成，**不能替代中国手语翻译，也尚未为聋哑人解决沟通问题**
- ❌ 桌宠表情联动可用，但"识别用户表情"仍属实验；生产链路没有本地微调模型
- ❌ 不声称已落地社区或获得政策背书
- ❌ 不做视障/老年目标用户的对照实验（voice_metrics 614 条以开发者日常使用为主）
- ❌ 不直接购票支付（只做查询和页面入口）
- ⚠️ 实时航班走飞猪/飞常准外部 API，不承诺第三方接口稳定性；余票查询受 12306 cookie 时效影响
- ✅ 车站节点 6513 条为本地只读 SQLite；所有自动化测试可复现，数据全部来自真实运行

## License

本项目为挑战杯参赛作品，暂不开放商用。

---

> **挑战杯 B 类 · 科技发明制作** · 2026-12 · 大一学生 + AI 协作完成

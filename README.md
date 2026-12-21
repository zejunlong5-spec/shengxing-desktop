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
| 🧑‍🤝‍🧑 **AgentTeam 协作** | 14 个角色 × 25 个 Skill + 每 60 秒一轮后台守护，自动巡检/清理/整理/双端推送 |

<!-- AGENT_TEAM:BEGIN（由 cleaner.py --doc-sync 自动维护，勿手改） -->
## AgentTeam 协作开发体系

声行的开发与运维由一套 **14 角色 × 25 Skill** 的 AgentTeam 实时协同体系承担，不靠人工逐项触发：

| 能力 | 说明 |
|------|------|
| 14 个角色 | 经理 / 清理师 / 巡警 / 后端 / 前端 / QA / 语音 / 安全 / 发布 / 文档 / AI 训练 / 记忆训练 / 优化师 / 角色守护 |
| 实时守护 | `team_daemon.py` 每 60s 一轮：5min 巡警、10min 清理 + 后端探测、15min 角色守护、30min 整理 + 前端/QA、60min 语音/安全/发布/文档/训练、6h GitHub 侦察、12h 出行/记忆 E2E |
| 共享知识库 | `team_knowledge_base.md` 统一事实与铁律；`role_inbox/` 异常派单，`team_events.jsonl` 事件流 |
| 安全边界 | 后台巡检只读、不杀进程；改进先入 `patch_queue`，声行软件重启后生效；清理师只清白名单缓存 |
| 双端同步 | 每 30min 自动 `git add -A → commit → push` 到 GitHub 与 Gitee |
| 文档同步 | 每 30min 自动把角色/Skill 数、守护轮次同步到本 README 与作品介绍页（最近同步 2026-12-21 10:10，守护第 247 轮） |

AgentTeam 编排文件位于工作区 `.trae/agent-team/`（`COORDINATOR.md` / `roles/` / `scripts/`），各角色专属 Skill 在 `.trae/skills/`。
<!-- AGENT_TEAM:END -->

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

> AgentTeam 协作体系位于工作区 `.trae/agent-team/`（`COORDINATOR.md` / `roles/` / `scripts/team_daemon.py` 等），14 个角色与 25 个 Skill 的绑定与调度见该目录。

## 测试状态

| 测试 | 结果 |
|------|------|
| vitest 前端 | ✅ **31 文件 / 353 用例全过** |
| pytest 后端 | ✅ **652 passed** |
| API 烟测 | ✅ **17/18 全通**（唯一失败：新闻热点外部限流） |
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

声行是**场景化试点**，不是完整无障碍读屏器：

- ❌ 不替代 Windows 讲述人 / VoiceOver
- ❌ 不声称已落地社区或获得政策背书
- ❌ 不做视障/老年目标用户的对照实验（voice_metrics 614 条以开发者日常使用为主）
- ❌ 不直接购票支付（只做查询和页面入口）
- ⚠️ 实时航班走飞猪/飞常准外部 API，不承诺第三方接口稳定性；余票查询受 12306 cookie 时效影响
- ✅ 车站节点 6513 条为本地只读 SQLite；所有自动化测试可复现，数据全部来自真实运行

## License

本项目为挑战杯参赛作品，暂不开放商用。

---

> **挑战杯 B 类 · 科技发明制作** · 2026-12 · 大一学生 + AI 协作完成

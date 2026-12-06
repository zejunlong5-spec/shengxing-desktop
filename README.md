# 语音日历：面向校园场景的多模态智能日程助手

> 第二十届“挑战杯”全国大学生课外学术科技作品竞赛 · 校内选拔赛
> 参赛类别：科技发明制作 B 类（信息技术） · 作品阶段：可运行系统

## 作品简介

语音日历以“说一句话”为入口，将语音识别、意图解析、日程管理、冲突检测、主动提醒与出行规划收敛到同一条链路：
说一句话即可新增 / 查询 / 修改 / 删除日程，或直接发起火车票查询并生成行程计划。
系统采用本地优先架构，前端 IndexedDB 缓存 + 后端 SQLite 双写，弱网或后端不可用时仍可查看和编辑本地日程。

## 参赛信息

| 项目 | 内容 |
| --- | --- |
| 竞赛名称 | 第二十届“挑战杯”全国大学生课外学术科技作品竞赛校内选拔赛 |
| 参赛类别 | 科技发明制作 B 类 |
| 作品名称 | 语音日历：面向校园场景的多模态智能日程助手 |
| 申报单位 | （二级学院 / 校区 待填写） |
| 团队成员 | （待填写） |
| 指导教师 | （待填写） |
| 负责人及联系方式 | （待填写） |

> 参赛信息集中配置在 `frontend/src/config/project.js`，页面标题、页脚与作品介绍页会自动同步，提交前替换“待填写”内容即可。

## 主要功能

- 语音日程：语音新增、查询、修改、删除日程，支持相对日期与时间段解析。
- 冲突检测：新增/改期时自动检测时段冲突，由用户确认后再写入。
- 主动提醒：后台轮询 + SSE 实时推送 + TTS 播报，不依赖页面常驻。
- 出行串联：识别出行意图后联动车站数据、12306 车次、天气与地铁信息生成行程计划。
- 本地优先：前端 IndexedDB 缓存，断网仍可查看与编辑，联网后自动同步。
- 成果统计：`/api/stats/overview` 实时汇总日程数量、语音请求量、成功率、平均响应耗时、近 7 天趋势等指标。

## 技术架构

| 层级 | 技术 |
| --- | --- |
| 交互层 | Vue 3、Vite、Element Plus、Pinia、IndexedDB |
| 语音语义层 | 本地 Vosk 离线语音识别（可选阿里云）、LLM 意图解析、规则引擎兜底、模糊事件匹配 |
| 业务服务层 | FastAPI、日程 CRUD、冲突检测、SSE、12306 / 天气 / 地铁 |
| 数据层 | SQLite（WAL）、本地优先同步、运行指标埋点 |

## 快速启动

### 环境要求

- Python 3.12（后端依赖见 `calendar_backend/requirements.txt`）
- Node.js 22+（前端）
- ffmpeg（语音音频校验与解码）

### 本地启动

```bash
# 后端
cd calendar_backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000

# 前端（另开终端）
cd frontend
npm install
npm run dev
```

访问 http://127.0.0.1:5173/ ，后端 API 文档在 http://127.0.0.1:8000/docs 。
Windows 也可直接双击根目录的 `启动语音日历-本地环境.bat`。

### 离线语音模型

默认使用本地 Vosk 中文小模型，需在首次运行前下载并解压到 `calendar_backend/models/`：

- 下载：https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip
- 解压后确保目录为 `calendar_backend/models/vosk-model-small-cn-0.22/`（内含 `am/`、`conf/` 等）

模型约 42MB，未打包进提交压缩包；缺失时仅语音识别不可用，其余功能不受影响。

### Docker 部署

```bash
docker compose up --build
```

默认映射 8000 端口；数据持久化在 `./data`。

### 环境变量

复制 `calendar_backend/.env.example` 为 `.env`，按需填写：

- `ASR_BACKEND`：语音识别后端，默认 `vosk`（本地离线，无需密钥）；可选 `aliyun`
- `VOSK_MODEL_PATH`：本地模型目录（默认 `calendar_backend/models/vosk-model-small-cn-0.22`）
- `ALI_NLS_APP_KEY` / `ALIBABA_ACCESS_KEY_ID` / `ALIBABA_ACCESS_KEY_SECRET`：仅 `ASR_BACKEND=aliyun` 时需要
- `ANTHROPIC_API_KEY`：LLM 语义解析（不配置则走规则兜底）
- `DASHSCOPE_API_KEY`：TTS 播报
- `RAIL_COOKIE`：12306 会话（可选，自动获取公开会话）

## 成果统计接口

每次语音识别都会向本地 `voice_metrics` 表写入一条指标（意图、动作、解析路径、置信度、耗时、成功与否）。
作品介绍页通过 `GET /api/stats/overview` 读取实时统计，不使用预设数据：

```json
{
  "events": { "total": 0, "today": 0, "this_week": 0, "this_month": 0 },
  "voice": { "total": 0, "success_rate": 0, "avg_latency_ms": 0, "daily": [] },
  "system": { "stations": 3694, "db_size_kb": 0, "llm_configured": true }
}
```

## 目录结构

```
calendar_backend/    FastAPI 后端（routes / agenda / utils / metrics.py）
frontend/            Vue 3 前端（components / composables / stores / config）
docker-compose.yml   Docker 部署
Dockerfile           多阶段构建（前端产物 + 后端）
```

## 说明

本作品为在校学生课外学术科技作品，代码与文档均为团队原创；引用第三方开源库已在依赖清单中注明。

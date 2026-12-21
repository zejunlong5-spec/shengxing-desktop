# 架构与关键路径

## 三层结构

```
Electron 主进程 (frontend/electron/main.cjs)
  ├─ 创建主窗口 / 桌宠窗口 (electron/pet/main.js)
  ├─ 启动并守护 Python 后端 (backendSupervisor / watchdog.cjs)
  └─ preload.cjs 暴露 window.electron（computerAction / 语音 / 手语 / 记忆等 IPC）
        │
        ▼
FastAPI 后端 (calendar_backend/main.py, uvicorn 127.0.0.1:8000)
  ├─ routes/   schedule, train, flight, memory, voice, vision, sign, workflow, stats ...
  ├─ agent/    agent 循环、工具注册 (tools.py)、记忆 (memory.py)、embedding.py、LLM 适配
  ├─ workflow/ 工作流录制与回放（独立 SQLite）
  ├─ funasr_streaming.py / funasr_asr.py / whisper_asr.py / cloud_asr.py  ← 多 ASR 后端
  └─ db.py     SQLite：日程、记忆、FTS5、sqlite-vec 向量表
        │
        ▼
Vue 3 前端 (frontend/src, vite 构建到 frontend/dist)
  ├─ App.vue 主界面（对话、日程、面板切换）
  ├─ components/ AgentChat、MemoryPanel、ProjectIntro、SignPanel ...
  ├─ composables/ useRecorder（录音+流式 ASR）、useSpeech、useVoicePipeline ...
  └─ pet/ 桌宠渲染与事件触发 (petTrigger.js)
```

## 关键路径

| 项 | 路径 |
|----|------|
| 开发仓库 | `D:\timeplay\TimePlay` |
| 前端源码 | `frontend/src`，构建产物 `frontend/dist` |
| Electron 源码 | `frontend/electron` |
| 后端源码 | `calendar_backend` |
| 后端测试 | `calendar_backend/tests`（pytest） |
| 前端测试 | `frontend/src/**/*.test.*`（vitest） |
| Electron 测试 | `frontend/electron/*.test.cjs`（node --test） |
| 生产安装目录 | `D:\timeplay\ShengXing`（`声行.exe` + `resources/app.asar` + `resources/calendar_backend`） |
| 生产后端代码 | `D:\timeplay\ShengXing\resources\calendar_backend`（**不在 asar 里**） |
| 生产 Python | `D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\python.exe` |
| 用户数据 | `%APPDATA%\声行\`（`calendar.db`、`crash.log`、各角色报告） |
| 后端健康检查 | `GET http://127.0.0.1:8000/api/health` |
| 团队运行配置 | `.trae/agent-team/`（调度脚本、角色配置、patch_queue） |
| 团队知识库（本目录） | `agent-team/` |

## 记忆系统（2026-12 更新）

- 主存储：`user_memory` 表（category + key 唯一）。
- 关键词召回：FTS5 虚表 + 触发器同步（`_ensure_fts_triggers`）。
- 语义召回：`user_memory_vec` 表（BLOB float32）+ `sqlite-vec` 扩展的 `vec_distance_L2`；
  向量由 `agent/embedding.py` 调智谱 `embedding-3` 生成（实际 **2048 维**，8192 字节）。
- 降级：`sqlite-vec` 或 embedding API 不可用时自动退回 FTS5 / LIKE，不阻塞主流程。
- 迁移：`_maybe_migrate_vec` 后台为旧记忆补向量，不阻塞启动。

## 语音链路

- 采集：`frontend/src/composables/useRecorder.js`（重写为更稳的状态机，16kHz 单声道 PCM）。
- 流式：WebSocket `ws://127.0.0.1:8000/api/voice/ws-stream`，协议 `init` → 二进制 PCM 帧 → `finish`。
- 引擎：`funasr_streaming.py` 两层——层 1 torch `AutoModel(streaming=True)` 每连接独立 cache；
  层 2 回退 `funasr_asr.py` exe 批处理 + 滑窗重识别。
- 批处理：`POST /api/voice/asr`；TTS：`POST /api/voice/synthesize`（前端用 AnalyserNode 做口型）。
- 预热：`main.py::_warmup_asr_safe` 按 `config.ASR_BACKEND` 分支预热，不再硬编码 Whisper。

## 手语与桌宠（测试中）

- 手语：`sign_hands.py`（MediaPipe HandLandmarker + GestureRecognizer 7 类 + 启发式兜底）、
  `sign_sequence.py`（21 landmarks 序列缓冲）、`sign_train.py` / `sign_auto_train.py`（sklearn MLP / 集成）、
  `sign_collect.py` / `sign_collect_all.py`（采集脚本）、`routes/sign.py`（状态、单帧、序列、训练录制）。
- 桌宠：`frontend/src/pet/main.js` 状态机 + `frontend/electron/pet/petTrigger.js` 事件→状态映射
  （提醒、工具成功/失败等）；表情贴图 `frontend/src/assets/pet/expr_*.png`。
- 边界：目前仅支持有限静态手势，不能替代中国手语翻译，见 `05-limits-and-roadmap.md`。

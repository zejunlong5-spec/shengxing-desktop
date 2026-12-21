# 近期改动清单（2026-12）

按主题归纳，每项都对应仓库中真实文件。提交号以 `git log` 为准。

## 已提交（截至 27cbc19）

| 提交 | 主题 | 要点 |
|------|------|------|
| 27cbc19 | 推理模型 thinking 参数适配 | 智谱/通义推理模型在请求里正确开关 thinking，避免空回复 |
| 3596456 | remember 工具自然语言拆分 | `remember(content=...)` 自动拆 key/value，模型不必严格按格式填参 |
| 81e50b1 | FunASR ASR + MCP stdio + 桌宠事件触发 | 新增 FunASR 后端、MCP stdio server、桌宠事件→状态触发 |
| fff05fb | 手语识别 Electron 完整链路 | 主进程 .env 顶层预加载修复、手语 IPC 全链路 |
| 696243e | 手语 → 桌宠联动 | 识别结果驱动桌宠反馈 |
| bde88cf | 手语识别面板 SignPanel.vue | 摄像头选择、识别结果展示 |
| 37d6b24 | MediaPipe 手语识别后端 sign_hands | 21 landmarks 检测 + 手势分类 |
| 7215150 | 工作流 tool_call 录制/回放 | recorder 捕获 LLM 工具调用，replayer 回放 |
| 575410c | 独立 Silero VAD 引擎 | `/api/voice/vad/*` + 7 项单测 |
| 964f72d | 工作流录制与回放后端 | 独立 SQLite + 9 条 HTTP 路由 |
| 72c3256 | 对话式确认层扩展 | navigate_to / set_location 执行前确认 |
| b293d6d | 电脑控制精准增强 | UIAutomation 控件树 + 编号定位 |
| 7c407c2 | 恢复 cloud_asr.py | whisper_asr / zhipu_asr 公共依赖被误删后恢复 |

## 本轮工作区改动（待提交，已构建进安装包）

### 后端

- **语义记忆（sqlite-vec）**
  - 新增 `calendar_backend/agent/embedding.py`：智谱 `embedding-3` 向量化（2048 维 float32 BLOB），进程内缓存。
  - `db.py`：新增 `user_memory_vec` 表；`_try_load_vec` 加载 sqlite-vec 扩展并探测 `vec_distance_L2`；
    `_ensure_fts_triggers` 保证 FTS5 触发器存在；`_maybe_migrate_vec` 后台补旧记忆向量。
  - `agent/memory.py`：召回改为 向量 cosine + FTS5 + LIKE 融合，解决"窗户"搜不到"靠窗"的语义问题。
  - `routes/memory.py`：统一 `{status,message,data}` 包装；新增 `/list`、`/forget/{category}/{key}`、向量语义搜索、状态接口返回向量覆盖度。
  - `agent/tools.py`：新增 `_search_workflow` / `_run_workflow` 两个工具，工作流可被 Agent 直接调用。
- **流式语音**
  - 新增 `funasr_streaming.py`（两层引擎）。
  - `routes/voice.py`：新增 `/api/voice/ws-stream` WebSocket 路由，`init`/二进制 PCM/`finish` 三帧协议，统一 `_wrap` 返回。
  - `main.py`：启动时按 `ASR_BACKEND` 分支预热；显式按文件路径加载 `.env`；Windows 端口 `SO_REUSEADDR` 处理。
- **手语与训练**
  - `sign_hands.py`：懒加载 MediaPipe GestureRecognizer 单例；`landmarks_to_vector` 统一 63 维特征；启发式分类升级；`classify_gesture` 双保险（神经网络优先，失败退回启发式）。
  - 新增 `sign_sequence.py`（序列缓冲 + 可选 MLP 分类）、`sign_train.py`（MLP 训练脚本）、`sign_auto_train.py`（多数据源 + 增强 + 集成）、`sign_collect.py` / `sign_collect_all.py`（摄像头采集脚本）。
  - `routes/sign.py`：引擎状态、单帧检测、序列查询/重置、训练录制接口。
- **工作流**
  - `workflow/storage.py`：workflows.db 加载 sqlite-vec；`embed_workflow` / `search_workflow` / `embed_all_workflows`，失败降级 LIKE。
  - `routes/workflow.py`：路由返回统一包装，接入语义检索。
- **读屏 OCR 润色**
  - `routes/vision.py`：`chat()` 返回 `LLMResponse`，改为读取 `.content`（而非不存在的 `.text`），推理模型可回退 `reasoning_content`，修复润色输出变成 `LLMResponse(...)` 字符串的问题。

### 前端 / Electron

- `frontend/electron/main.cjs`：
  - 去掉开发 venv 的 `PYTHONPATH` 注入（依赖全部装在 `python-runtime/site-packages`）。
  - 后端退出/崩溃时不强杀独立存活的后端；新增 `portIsFree` 等 TIME_WAIT 处理，避免重启时 Errno 10048。
  - 音量/媒体控制走 `computerAction` 并语音播报。
- `frontend/electron/watchdog.cjs`：`doRestart` 改为 async；后端独立存活且端口占用时跳过清理直接重启主进程；只有孤儿进程才 taskkill。
- `frontend/electron/pet/main.js` + 新增 `frontend/electron/pet/petTrigger.js`：事件→桌宠状态映射（提醒/工具成功/失败等），带自动回落 idle。
- `frontend/src/composables/useRecorder.js`：录音状态机重写（约 650 行变更），流式 ASR 接入，降低中断与重复触发。
- `frontend/src/App.vue`：接入流式语音、音量/媒体指令、面板交互调整。
- `frontend/src/components/MemoryPanel.vue`：记忆列表/搜索/删除接入新接口，展示向量召回。
- `frontend/src/pet/main.js`：桌宠状态机与表情切换。
- 新增表情贴图：`frontend/src/assets/pet/expr_{blink,frown,mouth_open,smile,surprise}.png`。
- `frontend/src/components/ProjectIntro.vue`：作品介绍页内容更新（AgentTeam 分工、改动与边界）。

### 团队与运维

- `.trae/agent-team/scripts/popup_killer.py`：枚举进程时用 `QueryFullProcessImageNameW` 取完整路径；
  对 `python.exe` 增加路径白名单（shengxing / timeplay / calendar_backend / agent-team / python-runtime / .venv / funasr / llama 等），避免误杀后端与守护进程。
- 新增本目录 `agent-team/`：18 个角色 Skill 与 5 篇知识库。

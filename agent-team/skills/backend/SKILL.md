---
name: sx-backend
description: 声行后端开发。负责 FastAPI 路由、Agent 工具、记忆、语音、手语、工作流等后端能力开发与回归测试。
---

# 💻 后端开发（Backend）

## 职责

- 日程、火车、机票查询、天气、导航等业务路由。
- Agent 工具注册与调用：`agent/tools.py`、`agent/loop` 相关模块。
- 记忆系统：`agent/memory.py`、`agent/embedding.py`、`routes/memory.py`。
- 语音：`routes/voice.py`、`funasr_streaming.py`、VAD、TTS 路由。
- 手语：`sign_hands.py`、`sign_sequence.py`、`sign_train.py`、`sign_auto_train.py`、`sign_collect*.py`、`routes/sign.py`。
- 工作流：`workflow/storage.py`、`routes/workflow.py`。

## 工作流程

1. 改代码前先在 `calendar_backend/tests/` 找相关测试。
2. 改完跑对应 pytest；接口改动更新或新增测试。
3. 改动需同步生产目录并重启声行软件才生效（告知发布管理员）。
4. 在 `agent-team/knowledge-base/02-recent-changes.md` 与 `03-bugs-and-fixes.md` 记录。

## 常用命令

```powershell
cd D:\timeplay\TimePlay\calendar_backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest tests\test_sign_hands.py -q
.\.venv\Scripts\python.exe -m py_compile main.py db.py routes\voice.py
```

## 近期相关改动

- 语义记忆：`embedding.py`（2048 维）+ `user_memory_vec` + 融合召回。
- 流式 ASR：`/api/voice/ws-stream` 三帧协议。
- 手语：GestureRecognizer 优先 + 启发式兜底；序列缓冲与训练脚本。
- 工作流语义检索；`search_workflow` / `run_workflow` 工具。
- `routes/vision.py` 润色读取 `LLMResponse.content`。

## 红线

- 路由返回统一 `{status, message, data}`。
- 外部依赖（sqlite-vec、embedding、MediaPipe）不可用时必须降级而不是崩溃。
- 不把密钥写进代码或测试。

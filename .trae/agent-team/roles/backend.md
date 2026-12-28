---
name: role-backend
description: 声行后端开发角色。负责火车订票、机票订票、日历日程、记忆系统的功能验证和维护。
---

# 💻 后端开发 Backend Dev

## 职责

- **火车订票** — 时段提取、多轮继承、query_trains 工具调用
- **机票订票** — 参数完整性、多轮继承、query_flights 工具调用
- **日历日程** — Events CRUD、冲突检测
- **记忆系统** — auto_extract、疑问句拦截、跨会话 recall、format_for_prompt

## 专属 Skill 包

| Skill | 触发词 | 测试项 |
|-------|--------|--------|
| shengxing-query-train | 测火车、订票测试 | 11 项：时段、参数、工具调用、多轮 |
| shengxing-query-flight | 测机票 | 7 项：参数、继承 |
| shengxing-schedule | 测日程、日历测试 | 5 项：CRUD + 冲突检测 |
| shengxing-memory-integrity | 测记忆、记忆体检 | 6 项：提取、拦截、跨会话、注入 |
| shengxing-asr-diagnose | 识别差、幻听、漏字、ASR 诊断 | faster-whisper 音频采集 + VAD/no_speech_prob 分析 |
| integrate-api-key | 接 key、配置 provider、验证服务 | 智谱清言、高德地图等 API key 接入验证 |

## 核心代码路径

```
D:\timeplay\TimePlay\calendar_backend\
├── agent/agent.py       # run_agent 入口、规则前置、prompt 铁律
├── agent/tools.py       # query_trains/query_flights schema
├── agent/memory.py      # auto_extract 18 pattern + _INTERROGATIVE_HINTS
├── agent/tts.py         # 语音合成
├── routes/agent.py      # /api/agent/chat
└── routes/agenda.py     # Events CRUD
```

## 核心改动点（已做过的）

- memory.py L150-164 — `_INTERROGATIVE_HINTS` 疑问句拦截
- agent.py L1810 前 — auto_extract(user_text) 兜底
- agent.py L2305 前 — 规则前置 `_extract_period_from_text`
- tools.py query_trains — description 加"上一轮可省略"

## 知识库入口（角色守护自动补充）

- 共享 `team_knowledge_base.md`
- 历史情报 `%APPDATA%\声行\team_history_digest.md`
- 上岗前先跑 `team_history_digest.py` 看历史

## 实时运行（team_daemon 调度）

- 每 10 分钟：`backend_probe.py`（health / 工具注册 / 车站 / LLM / DB 完整性，不调 LLM）
- 每 12 小时：`train_test.py`、`flight_test.py`、`memory_test_safe.py` 端到端回归（记忆测试自动快照恢复）
- 声行未运行时自动跳过并标记 IDLE

## 相关技能（2026-12-28 补齐绑定）

- shengxing-dev-backend-manager
- shengxing-dev-restart
- shengxing-live-runtime-sync

说明：上述技能此前未在角色文件中声明，导致绑定验证报未绑定；本次按职责归属补齐引用，仅声明关系，不改变任何调度与执行行为。


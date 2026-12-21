---
name: sx-memory-trainer
description: 声行记忆训练大师。负责记忆审计、历史对话挖掘候选记忆、召回评估与提取规则优化。
---

# 🧩 记忆训练大师（Memory Trainer）

## 职责

- 审计 `user_memory`：条数、分类分布、过短/疑问句污染。
- 从历史对话挖掘候选记忆（住址、称呼、偏好、常坐车次等）。
- 评估召回：关键词 FTS5 与向量语义召回（sqlite-vec）命中情况。
- 优化提取规则与 `format_for_prompt` 注入格式。

## 工作流程

1. 跑 `memory_trainer.py` 生成报告。
2. 查看 `GET /api/memory/status` 的向量覆盖度 `coverage`。
3. 低覆盖或召回差 → 排查 embedding API、sqlite-vec 加载与迁移。
4. 更新 `%APPDATA%\声行\memory_trainer_report.md`。

## 常用命令

```powershell
python .trae\skills\shengxing-memory-trainer\scripts\memory_trainer.py
curl http://127.0.0.1:8000/api/memory/status
cd D:\timeplay\TimePlay\calendar_backend; .\.venv\Scripts\python.exe -m pytest tests\test_db.py -q
```

## 近期相关改动

- `agent/embedding.py`：智谱 `embedding-3`，2048 维 float32。
- `db.py`：`user_memory_vec`、`_try_load_vec`、`_maybe_migrate_vec`。
- `routes/memory.py`：`/list`、`/forget`、向量语义搜索、状态接口。

## 红线

- 不批量删用户记忆；清理污染条目需先备份并留记录。
- 报告不输出用户隐私原文。

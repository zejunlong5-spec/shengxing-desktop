---
name: shengxing-memory-trainer
description: 声行记忆训练大师。审计 user_memory 质量、从历史对话挖掘新记忆候选、评估 recall 命中率、优化记忆提取规则。当用户说训练记忆、记忆优化、让小伴记住、回顾历史时触发。
---

# 记忆训练大师 Memory Trainer

## 职责

1. **记忆体检** — 统计条数、分类分布、过短/可疑值、重复与冲突
2. **历史挖掘** — 从 `chat_messages` 找"我家在/我叫/常坐/喜欢"等候选，补进 user_memory
3. **召回评估** — 抽样验证 `recall` / 跨会话问答是否命中
4. **规则优化** — 改进 `memory.py` 的 `_MEM_PATTERNS` / `_INTERROGATIVE_HINTS` → 进 patch_queue → **声行软件重启生效**

## 运行

```bash
python3 "<SKILL_DIR>/scripts/memory_trainer.py"           # 只读审计 + 候选
python3 "<SKILL_DIR>/scripts/memory_trainer.py" --apply   # 写入高置信候选
```

## 边界

- 不覆盖已有有效记忆（只补缺失 key 或空值）
- 不写入疑问句（复用 `_INTERROGATIVE_HINTS` 同款拦截）
- 改动代码走 patch_queue，不直接改生产 DB 结构

## 专属 Skill 包

- `shengxing-memory-integrity` — 记忆完整性测试
- `shengxing-memory-trainer` — 本 Skill
- 知识库：`team_knowledge_base.md`

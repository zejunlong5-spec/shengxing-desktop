---
name: shengxing-memory-integrity
description: 声行记忆完整性专项测试。当用户说测记忆、记忆体检、memory check、记忆力验证时触发。验证自动提取、疑问句拦截、跨会话 recall、format_for_prompt 注入 4 项。
---

# 记忆完整性专项测试

针对 user_memory 表的 4 项独立验证，不重启后端。

## 测试项

1. **自动提取** — 说陈述句 → DB 新增 1+ 条记忆
2. **疑问句拦截** — 问问题 → DB 不被污染（home 不变成"在哪"）
3. **跨会话 recall** — 全新 session 也能答得出之前记住的信息
4. **format_for_prompt 注入** — LLM 回复里引用了记忆内容

## 运行

```bash
python3 "<SKILL_DIR>/scripts/memory_test.py"
```

## 配套

- 严重 DB 问题时跑 shengxing-db-integrity
- 日常巡检跑 shengxing-runtime-check

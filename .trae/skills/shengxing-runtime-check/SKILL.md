---
name: shengxing-runtime-check
description: 声行运行时三合一体检。后台快速扫描 Python 同步状态、API 健康、DB 记忆污染，不影响用户正常使用。当用户说体检、检查、查健康、诊断运行时、runtest 时触发。不用于全量 rebuild 或 crash 深入分析。
---

# 运行时体检（三合一）

一条命令快速确认声行运行状态：
1. **Python 同步扫描** — 开发 vs 生产的 .py 文件哈希差异
2. **后端 API 健康** — health + llm + tools + 记忆注入
3. **DB 污染扫描** — auto_extract 疑问句污染检测 + 条数统计 + 跨会话 recall 验证

## 执行

```bash
python3 "<SKILL_DIR>/scripts/runtime_check.py"
```

SKILL_DIR = 本 Skill 所在目录。脚本自包含，不需要额外参数。

## 输出格式

```
═══════════════════════════════════════
声行运行时体检  [时间戳]
═══════════════════════════════════════

【Python 同步】
  ✅ agent/memory.py 一致
  ❌ agent/agent.py 不一致
     源: calendar_backend/agent/agent.py
     目标: ShengXing/resources/calendar_backend/agent/agent.py
  摘要: 9/10 文件一致，1 个需同步

【后端健康】
  ✅ health        pid=46828
  ✅ llm status    豆包 (doubao)
  ✅ agent/tools   12 个工具
  ✅ 记忆注入      4 条可用

【DB 状态】
  ✅ user_memory   4 条
  ✅ 污染扫描      0 条可疑
     (没出现 value=在哪/什么/哪类 等疑问句残留)
  ✅ 跨会话 recall  答得出（全新 session）

═══════════════════════════════════════
体检完成: 11/12 通过
```

## 陷阱

| 问题 | 处理 |
|------|------|
| Python 不一致 | 打印 `shengxing-python-sync` Skill 提示 |
| API 不通 | 提示执行 `shengxing-rebuild-smoke-test` Skill |
| DB 被污染 | 打印具体哪条脏数据 + 建议执行 DELETE |
| 全部通过 | 打印 "✅ 一切正常" + 当前后端 PID 和 DB 条数 |

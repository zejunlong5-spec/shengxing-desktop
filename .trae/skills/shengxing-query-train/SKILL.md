---
name: shengxing-query-train
description: 声行火车订票功能专项测试。当用户说测火车、订票测试、查票验证、query_trains 检查、火车功能测试时触发。验证时段提取、多轮继承、无追问三条铁律。
---

# 火车订票专项测试

针对声行火车订票功能的 6 项验证，独立运行，不重启后端。

## 测试项（6 项）

1. **时段提取** — "明天早上武汉到西宁的火车" → departure_time 非空
2. **无追问时段** — 回复里不应有"请问/哪个时段"
3. **LLM 调了 query_trains** — steps 里有 query_trains tool call
4. **query_trains 参数** — from_station / to_station / start_date 都填了
5. **返回了车次** — 回复里有 G/D 车次号
6. **多轮继承** — 同一 session 再问"那坐飞机呢" → 继承 from/to/date 改 query_flights

## 运行

```bash
python3 "<SKILL_DIR>/scripts/train_test.py"
```

SKILL_DIR = 本 Skill 所在目录。脚本自包含，需要后端运行中（localhost:8000）。

## 配套 Skill

- 后端没起来时先跑 shengxing-rebuild-smoke-test
- 日常体检跑 shengxing-runtime-check

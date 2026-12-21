---
name: shengxing-query-flight
description: 声行机票订票功能专项测试。当用户说测机票、机票测试、航班验证、query_flights 检查时触发。验证参数完整性和价格返回。
---

# 机票订票专项测试

针对机票查询的 5 项独立验证，后端运行中即可。

## 测试项

1. **LLM 调了 query_flights** — steps 有 query_flights tool call
2. **参数完整性** — from_city / to_city / date 都填了
3. **时段提取** — 有 departure_time（如果用户说了早/晚）
4. **多轮继承** — 从火车对话继承 from/to/date（复用同一 session）
5. **返回价格/航班号** — 回复里有价格或 CA/MU/CZ 航班号

## 运行

```bash
python3 "<SKILL_DIR>/scripts/flight_test.py"
```

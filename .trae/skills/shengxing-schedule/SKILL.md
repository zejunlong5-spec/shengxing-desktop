---
name: shengxing-schedule
description: 声行日历日程功能专项测试。当用户说测日程、日历测试、事件 CRUD、schedule 验证时触发。验证创建/查询/修改/冲突检测/删除 5 项。
---

# 日历日程专项测试

针对 Events API 的 5 项独立验证，带冲突自动重试。

## 测试项

1. **创建事件** — POST /api/events（冲突自动换时间重试最多 3 次）
2. **查询详情** — GET /api/events/{id}
3. **修改事件** — PUT /api/events/{id} 改 title + event_time
4. **冲突检测** — 同时间再创建，应返回 409 conflict
5. **删除事件** — DELETE /api/events/{id}

## 运行

```bash
python3 "<SKILL_DIR>/scripts/schedule_test.py"
```

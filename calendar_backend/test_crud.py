"""
Day1 数据层验证脚本。
运行方式：python test_crud.py
"""
from db import init_db, get_db
from crud import *

# 清空旧数据，确保每次运行独立
with get_db() as conn:
    conn.execute("DELETE FROM events")
init_db()

# ── 添加事件 ──────────────────────────────────────────────────
id1 = add_event('周会', '2026-06-01', '10:00', category='工作')
id2 = add_event('看医生', '2026-06-01', '15:00')
assert len(get_events_by_date('2026-06-01')) == 2, "FAIL: 6月1日应有2个事件"

# ── 按ID查询 ──────────────────────────────────────────────────
event = get_event_by_id(id1)
assert event is not None, "FAIL: 应能查到事件"
assert event['title'] == '周会', "FAIL: 标题应为周会"

# ── 更新事件 ──────────────────────────────────────────────────
update_event(id1, event_time='10:30')
event = get_event_by_id(id1)
assert event['reminded'] == 0, "FAIL: 时间改了，reminded 应自动重置为0"
assert event['event_time'] == '10:30', "FAIL: 时间应为10:30"

# ── 搜索事件 ──────────────────────────────────────────────────
results = search_events('周会')
assert len(results) == 1, "FAIL: 搜索周会应有1条结果"

# ── 按月查询 ──────────────────────────────────────────────────
results = get_events_by_month(2026, 6)
assert len(results) == 2, "FAIL: 6月应有2个事件"

# ── 获取全部事件 ──────────────────────────────────────────────
results = get_all_events()
assert len(results) == 2, "FAIL: 总共应有2个事件"

# ── 删除事件 ──────────────────────────────────────────────────
delete_event(id2)
assert len(get_events_by_date('2026-06-01')) == 1, "FAIL: 删除后6月1日应有1个事件"

# ── 删除不存在的事件 ──────────────────────────────────────────
result = delete_event(999)
assert result == False, "FAIL: 删除不存在的事件应返回False"

# ── 更新不存在的字段 ──────────────────────────────────────────
result = update_event(id1, invalid_field='test')
assert result == False, "FAIL: 无效字段更新应返回False"

# ── 提醒扫描 ──────────────────────────────────────────────────
pending = get_pending_reminders()
# 刚添加的事件在当前时间窗口内可能被扫到，也可能不会
# 只验证函数不报错即可
assert isinstance(pending, list), "FAIL: get_pending_reminders 应返回list"

print('数据层全部通过 [OK]')

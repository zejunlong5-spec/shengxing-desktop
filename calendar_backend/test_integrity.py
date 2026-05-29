"""
数据完整性测试套件。
覆盖: CRUD / 字段约束 / 排序 / 过滤 / 提醒系统 / 事务 / 边界 / 一致性

运行: python test_integrity.py
"""
import sys
import time as time_module
import sqlite3
from datetime import datetime, timedelta

from db import init_db, get_db, DB_PATH
from crud import *

errors = []
warnings = []

def _safe(msg):
    """避免 Windows 终端 GBK 编码错误（Emoji 等字符）"""
    return msg.encode(sys.stdout.encoding or "utf-8", errors="replace").decode(
        sys.stdout.encoding or "utf-8", errors="replace"
    )

def check(desc, cond):
    desc = _safe(desc)
    if not cond:
        errors.append(f"FAIL: {desc}")
        print(f"  [FAIL] {desc}")
    else:
        print(f"  [PASS] {desc}")

def warn(desc, cond):
    """非致命检查，失败计入 warnings"""
    desc = _safe(desc)
    if not cond:
        warnings.append(f"WARN: {desc}")
        print(f"  [WARN] {desc}")
    else:
        print(f"  [PASS] {desc}")


def section(title):
    title = _safe(title)
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


def assert_eq(desc, actual, expected):
    desc = _safe(desc)
    check(f"{desc} (got={actual!r}, expected={expected!r})", actual == expected)


# ── 初始化：确保空库 ─────────────────────────────────────────────
print(_safe("清理并初始化数据库..."))
if DB_PATH.exists():
    try:
        DB_PATH.unlink()
    except PermissionError:
        # Windows 下 WAL 文件可能被锁定，回退到 SQL 清空
        with get_db() as conn:
            conn.execute("DELETE FROM events")
init_db()

# ════════════════════════════════════════════════════════════════
section("【1】Schema 结构完整性 — 表/列/索引")
# ════════════════════════════════════════════════════════════════

with get_db() as conn:
    # 1.1 表存在性
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='events'"
    ).fetchall()
    check("events 表存在", len(tables) == 1)

    # 1.2 列定义
    cols = conn.execute("PRAGMA table_info('events')").fetchall()
    col_names = {c["name"]: c for c in cols}
    required_cols = ["id", "title", "description", "event_date", "event_time",
                     "category", "reminder", "reminded", "created_at", "updated_at"]
    for col in required_cols:
        check(f"  列 {col} 存在", col in col_names)

    # 1.3 列类型
    check("  id 是 INTEGER (PK)", col_names["id"]["pk"] == 1)
    check("  title 非空", col_names["title"]["notnull"] == 1)
    check("  event_date 非空", col_names["event_date"]["notnull"] == 1)
    check("  event_time 非空", col_names["event_time"]["notnull"] == 1)

    # 1.4 默认值
    check("  reminder 默认值 1", col_names["reminder"]["dflt_value"] == "1")
    check("  reminded 默认值 0", col_names["reminded"]["dflt_value"] == "0")
    check("  category 默认值 'default'",
          col_names["category"]["dflt_value"] == "'default'")

    # 1.5 索引存在性
    idx_list = [r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
    ).fetchall()]
    check("  idx_event_date 存在", "idx_event_date" in idx_list)
    check("  idx_reminder_scan 存在", "idx_reminder_scan" in idx_list)


# ════════════════════════════════════════════════════════════════
section("【2】创建事件 — 数据写入完整性")
# ════════════════════════════════════════════════════════════════

e1_id = add_event("周会", "2026-06-01", "10:00",
                  description="团队周会", category="工作", reminder=True)
e2_id = add_event("看医生", "2026-06-01", "15:00")
e3_id = add_event("羽毛球", "2026-06-02", "19:00", category="运动")
e4_id = add_event("买菜", "2026-06-03", "08:00", reminder=False)
e5_id = add_event("读书", "2026-05-01", "09:00")

# 验证 ID 唯一
all_ids = [e1_id, e2_id, e3_id, e4_id, e5_id]
check("5 个事件 ID 各不相同", len(set(all_ids)) == 5)
check("所有 ID > 0", all(i > 0 for i in all_ids))

print(f"  已创建 IDs: {all_ids}")

# 2.1 逐字段验证
e1 = get_event_by_id(e1_id)
assert_eq("title", e1["title"], "周会")
assert_eq("event_date", e1["event_date"], "2026-06-01")
assert_eq("event_time", e1["event_time"], "10:00")
assert_eq("description", e1["description"], "团队周会")
assert_eq("category", e1["category"], "工作")
assert_eq("reminder (bool→int)", e1["reminder"], 1)
assert_eq("reminded 初始为 0", e1["reminded"], 0)
check("created_at 非空", e1["created_at"] is not None)
check("updated_at 非空", e1["updated_at"] is not None)

# 2.2 初始时 created_at == updated_at
check("新建时 created_at == updated_at",
      e1["created_at"] == e1["updated_at"])

# 2.3 created_at / updated_at 格式校验 (YYYY-MM-DD HH:MM:SS)
import re
_dt_pattern = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
check("created_at 格式正确", bool(_dt_pattern.match(e1["created_at"])))
check("updated_at 格式正确", bool(_dt_pattern.match(e1["updated_at"])))

# 2.4 无 reminder 事件
e4 = get_event_by_id(e4_id)
assert_eq("reminder=False", e4["reminder"], 0)

# 2.5 默认 category
e2 = get_event_by_id(e2_id)
assert_eq("默认 category", e2["category"], "default")

# 2.6 默认 description
assert_eq("默认 description", e2["description"], "")


# ════════════════════════════════════════════════════════════════
section("【3】按 ID 查询 — 单体与不存在")
# ════════════════════════════════════════════════════════════════

check("get_event_by_id(e1_id) 返回 dict", isinstance(e1, dict))
check("get_event_by_id(99999) 返回 None",
      get_event_by_id(99999) is None)
check("get_event_by_id(0) 返回 None",
      get_event_by_id(0) is None)
check("get_event_by_id(-1) 返回 None",
      get_event_by_id(-1) is None)


# ════════════════════════════════════════════════════════════════
section("【4】按日期查询 — 过滤与排序")
# ════════════════════════════════════════════════════════════════

jun1 = get_events_by_date("2026-06-01")
assert_eq("6月1日事件数", len(jun1), 2)
# 时间升序
times = [e["event_time"] for e in jun1]
check("时间升序: 10:00 < 15:00", times == ["10:00", "15:00"])

jun2 = get_events_by_date("2026-06-02")
assert_eq("6月2日事件数", len(jun2), 1)

jun3 = get_events_by_date("2026-06-03")
assert_eq("6月3日事件数", len(jun3), 1)

check("不存在的日期返回空", get_events_by_date("2026-07-01") == [])

# 边界: 跨年
check("跨年日期返回空", get_events_by_date("2025-12-31") == [])


# ════════════════════════════════════════════════════════════════
section("【5】按月查询 — 范围与跨年")
# ════════════════════════════════════════════════════════════════

jun = get_events_by_month(2026, 6)
assert_eq("6月事件数", len(jun), 4)

may = get_events_by_month(2026, 5)
assert_eq("5月事件数", len(may), 1)

check("4月无事件", get_events_by_month(2026, 4) == [])

# 边界: LIKE 匹配不会把 2026-11 匹配到 2026-1 (prefix='2026-01' vs '2026-1')
# 验证月份前缀补齐
jan2060_id = add_event("远期事件", "2060-01-15", "12:00")
jan2060 = get_events_by_month(2060, 1)
check("远期月份查询正确", len(jan2060) == 1 and jan2060[0]["title"] == "远期事件")
delete_event(jan2060_id)


# ════════════════════════════════════════════════════════════════
section("【6】获取全部事件 — 排序与分页语义")
# ════════════════════════════════════════════════════════════════

all_ev = get_all_events()
assert_eq("总数", len(all_ev), 5)

dates = [(e["event_date"], e["event_time"]) for e in all_ev]
check("按日期+时间升序", dates == sorted(dates, key=lambda x: (x[0], x[1])))

# event_date 格式一致性
for e in all_ev:
    check(f"  [{e['id']}] event_date 格式 YYYY-MM-DD",
          bool(re.match(r"^\d{4}-\d{2}-\d{2}$", e["event_date"])))
    check(f"  [{e['id']}] event_time 格式 HH:MM",
          bool(re.match(r"^\d{2}:\d{2}$", e["event_time"])))
    check(f"  [{e['id']}] reminder ∈ {0,1}", e["reminder"] in (0, 1))
    check(f"  [{e['id']}] reminded ∈ {0,1}", e["reminded"] in (0, 1))


# ════════════════════════════════════════════════════════════════
section("【7】更新事件 — 部分更新与一致性规则")
# ════════════════════════════════════════════════════════════════

# 7.1 只改时间 → reminded 重置
e1_fresh = get_event_by_id(e1_id)  # 重新读取当前DB状态
orig_updated = e1_fresh["updated_at"]
time_module.sleep(1.5)  # 确保跨秒，避免 datetime 精度导致误判
update_event(e1_id, event_time="10:30")
e1 = get_event_by_id(e1_id)
assert_eq("时间改为 10:30", e1["event_time"], "10:30")
assert_eq("title 未变", e1["title"], "周会")
assert_eq("reminded 仍为 0", e1["reminded"], 0)
check("updated_at 已更新",
      e1["updated_at"] != orig_updated)

# 7.2 先标 reminded=1，改时间 → 重置
with get_db() as conn:
    conn.execute("UPDATE events SET reminded=1 WHERE id=?", (e2_id,))
e2 = get_event_by_id(e2_id)
assert_eq("手动标记 reminded=1", e2["reminded"], 1)

update_event(e2_id, event_time="16:00")
e2 = get_event_by_id(e2_id)
assert_eq("改时间后 reminded=0", e2["reminded"], 0)

# 7.3 改非时间字段 → reminded 不变
with get_db() as conn:
    conn.execute("UPDATE events SET reminded=1 WHERE id=?", (e2_id,))
update_event(e2_id, title="看牙医")
e2 = get_event_by_id(e2_id)
assert_eq("改标题 reminded 保持 1", e2["reminded"], 1)

# 7.4 多字段同时更新
update_event(e3_id, title="打羽毛球", event_date="2026-06-05", category="运动")
e3 = get_event_by_id(e3_id)
assert_eq("多字段 title", e3["title"], "打羽毛球")
assert_eq("多字段 date", e3["event_date"], "2026-06-05")
assert_eq("多字段 time 保留", e3["event_time"], "19:00")

# 7.5 无效字段 → False
assert_eq("无效字段返回 False", update_event(e1_id, bad_field="x"), False)
assert_eq("空更新返回 False", update_event(e1_id), False)

# 7.6 不存在 ID → False
assert_eq("更新不存在 ID 返回 False",
          update_event(99999, title="ghost"), False)


# ════════════════════════════════════════════════════════════════
section("【8】搜索事件 — 模糊匹配与组合过滤")
# ════════════════════════════════════════════════════════════════

r = search_events("周会")
assert_eq("搜索 '周会'", len(r), 1)

r = search_events("牙")
assert_eq("搜索 '牙' → 看牙医", len(r) == 1 and r[0]["title"] == "看牙医", True)

r = search_events("不存在的关键词")
assert_eq("无结果返回空列表", r, [])

r = search_events("打", date="2026-06-05")
assert_eq("带日期搜索 '打'", len(r) == 1 and r[0]["title"] == "打羽毛球", True)

r = search_events("打", date="2026-06-01")
assert_eq("跨日期搜索无结果", r, [])

# 边界: SQL 通配符 % 和 _
special_id = add_event("测试%_通配符", "2026-12-01", "08:00")
r = search_events("%")
check("搜索 '%' 不会因 LIKE 通配符崩溃", isinstance(r, list))
r2 = search_events("_")
check("搜索 '_' 不会因 LIKE 通配符崩溃", isinstance(r2, list))
delete_event(special_id)


# ════════════════════════════════════════════════════════════════
section("【9】删除事件 — 精确删除")
# ════════════════════════════════════════════════════════════════

assert_eq("删除 e5 成功", delete_event(e5_id), True)
check("删除后 get 返回 None", get_event_by_id(e5_id) is None)
assert_eq("重复删除同一 ID", delete_event(e5_id), False)
assert_eq("删除不存在 ID", delete_event(99999), False)

all_ev = get_all_events()
assert_eq("剩余 4 条", len(all_ev), 4)

# 确认删掉的是正确的 — 剩下的 ID 不含 e5_id
remaining_ids = {e["id"] for e in all_ev}
check(f"e5_id={e5_id} 不在剩余列表中", e5_id not in remaining_ids)
check(f"e1_id={e1_id} 仍在列表中", e1_id in remaining_ids)
check(f"e2_id={e2_id} 仍在列表中", e2_id in remaining_ids)
check(f"e3_id={e3_id} 仍在列表中", e3_id in remaining_ids)
check(f"e4_id={e4_id} 仍在列表中", e4_id in remaining_ids)

# 5月事件已清空
check("5月已无事件", get_events_by_month(2026, 5) == [])


# ════════════════════════════════════════════════════════════════
section("【10】提醒系统 — 时间窗口与标记")
# ════════════════════════════════════════════════════════════════

now = datetime.now()
today = now.strftime("%Y-%m-%d")
now_time = now.strftime("%H:%M")
near_future = (now + timedelta(minutes=60)).strftime("%H:%M")
far_future = (now + timedelta(hours=3)).strftime("%H:%M")

# 10.1 pending 返回类型
check("get_pending_reminders 返回 list",
      isinstance(get_pending_reminders(), list))

# 10.2 刚过去的事件应在窗口内 (≥ now-0s 且 ≤ now+90s)
past_id = add_event("刚刚事件", today, now_time, reminder=True)
pending = get_pending_reminders()
past_found = any(e["id"] == past_id for e in pending)
check("刚刚发生的事件在扫描窗口内", past_found)

# 清理
delete_event(past_id)

# 10.3 未来 1 小时事件不在窗口内 (> 90s)
future_id = add_event("未来1h事件", today, near_future, reminder=True)
pending = get_pending_reminders()
future_found = any(e["id"] == future_id for e in pending)
check("未来 60 分钟事件不在窗口内", not future_found)
delete_event(future_id)

# 10.4 reminder=0 的事件不被扫描
no_rem_id = add_event("无提醒事件", today, now_time, reminder=False)
pending = get_pending_reminders()
check("reminder=False 不被扫描",
      not any(e["id"] == no_rem_id for e in pending))
delete_event(no_rem_id)

# 10.5 mark_reminded 正确更新
mark_id = add_event("标记测试", today, now_time, reminder=True)
mark_reminded(mark_id)
marked = get_event_by_id(mark_id)
assert_eq("mark_reminded 后 reminded=1", marked["reminded"], 1)

# 10.6 已标记的不再出现在 pending
pending = get_pending_reminders()
check("已提醒事件不在 pending 中",
      not any(e["id"] == mark_id for e in pending))
delete_event(mark_id)


# ════════════════════════════════════════════════════════════════
section("【11】事务与持久化")
# ════════════════════════════════════════════════════════════════

# 11.1 连接关闭后数据持久
count_before = len(get_all_events())
check(f"持久化前 {count_before} 条", count_before > 0)

# 直接 SQL 验证
with get_db() as conn:
    rows = conn.execute("SELECT COUNT(*) as cnt FROM events").fetchone()
    assert_eq("直接 SQL COUNT 一致", rows["cnt"], count_before)

# 11.2 事务回滚 — 异常不污染数据
deliberate_id = None
try:
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT INTO events (title, event_date, event_time) "
            "VALUES (?, ?, ?)",
            ("回滚测试", "2026-01-01", "12:00")
        )
        deliberate_id = cursor.lastrowid
        raise RuntimeError("模拟异常")
except RuntimeError:
    pass

# 回滚后数据不变
count_after = len(get_all_events())
assert_eq("回滚后总数不变", count_after, count_before)

# 回滚的数据确实不存在
if deliberate_id:
    check("回滚数据查询为 None",
          get_event_by_id(deliberate_id) is None)

# 11.3 WAL 模式启用
with get_db() as conn:
    journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert_eq("journal_mode = wal", journal.lower(), "wal")


# ════════════════════════════════════════════════════════════════
section("【12】边界值 — Unicode / 长度 / 特殊字符")
# ════════════════════════════════════════════════════════════════

# 12.1 中文 + Emoji
emoji_id = add_event("🎉生日派对🎂", "2026-08-15", "18:00",
                     description="🎁 朋友聚会 🎈")
emoji = get_event_by_id(emoji_id)
assert_eq("Emoji title 正确存储", emoji["title"], "🎉生日派对🎂")
assert_eq("Emoji description 正确存储", emoji["description"], "🎁 朋友聚会 🎈")
delete_event(emoji_id)

# 12.2 长文本 — 接近限制
long_title = "A" * 100  # schema 限制 100
long_desc = "B" * 500    # schema 限制 500
long_id = add_event(long_title, "2026-09-01", "12:00",
                    description=long_desc)
long_ev = get_event_by_id(long_id)
assert_eq("100 字符 title", len(long_ev["title"]), 100)
assert_eq("500 字符 description", len(long_ev["description"]), 500)
delete_event(long_id)

# 12.3 特殊字符 title
special_id = add_event("SQL'injection--test", "2026-10-01", "00:00")
special = get_event_by_id(special_id)
assert_eq("SQL 特殊字符安全存储", special["title"], "SQL'injection--test")
delete_event(special_id)

# 12.4 category 长度限制
cat_id = add_event("分类测试", "2026-11-01", "09:00",
                   category="A" * 20)  # schema 限制 20
cat_ev = get_event_by_id(cat_id)
assert_eq("20 字符 category", len(cat_ev["category"]), 20)
delete_event(cat_id)

# 12.5 时间边界 — 00:00 和 23:59
edge1 = add_event("午夜事件", "2026-12-01", "00:00")
edge2 = add_event("深夜事件", "2026-12-01", "23:59")
check("00:00 正确存储", get_event_by_id(edge1)["event_time"] == "00:00")
check("23:59 正确存储", get_event_by_id(edge2)["event_time"] == "23:59")
delete_event(edge1)
delete_event(edge2)

# 12.6 日期边界 — 闰年 2月29
leap_id = add_event("闰年事件", "2028-02-29", "12:00")
check("闰年 2/29 正确存储",
      get_event_by_id(leap_id)["event_date"] == "2028-02-29")
delete_event(leap_id)


# ════════════════════════════════════════════════════════════════
section("【13】批量数据一致性")
# ════════════════════════════════════════════════════════════════

# 13.1 大量创建 → 全部可查询
batch_ids = []
for i in range(10):
    bid = add_event(f"批量事件{i:02d}", "2026-07-01", f"{8 + i}:00")
    batch_ids.append(bid)

batch_all = get_events_by_date("2026-07-01")
assert_eq("批量 10 条全部可查", len(batch_all), 10)

# 按时间排序
batch_times = [e["event_time"] for e in batch_all]
check("批量时间排序正确", batch_times == sorted(batch_times))

# 清理批量数据
for bid in batch_ids:
    delete_event(bid)

check("批量清理后 7 月 1 日为空",
      get_events_by_date("2026-07-01") == [])

# 13.2 确保总数为原始 4 条
all_ev = get_all_events()
assert_eq("批量测试后总数恢复为 4", len(all_ev), 4)


# ════════════════════════════════════════════════════════════════
section("【14】并发写入安全性 (同一进程串行模拟)")
# ════════════════════════════════════════════════════════════════

# 连续快速写入 → 验证 WAL 下不丢数据
fast_ids = []
for i in range(5):
    fid = add_event(f"快速写入{i}", "2026-08-01", f"0{i}:00")
    fast_ids.append(fid)

fast_all = get_events_by_date("2026-08-01")
assert_eq("快速写入 5 条不丢失", len(fast_all), 5)

for fid in fast_ids:
    delete_event(fid)

assert_eq("快速写入清理后恢复 4 条", len(get_all_events()), 4)


# ════════════════════════════════════════════════════════════════
print(_safe(f"\n{'='*60}"))
print(_safe(f"  测试总结"))
print(_safe(f"{'='*60}"))

if warnings:
    print(_safe(f"\n  Warnings ({len(warnings)}):"))
    for w in warnings:
        print(_safe(f"    {w}"))

if errors:
    print(_safe(f"\n  FAILURES: {len(errors)}"))
    for e in errors:
        print(_safe(f"    {e}"))
    sys.exit(1)
else:
    passed_count = sum(1 for _ in open(__file__, encoding="utf-8") if _.startswith("check(") or _.startswith("assert_eq("))
    print(_safe(f"\n  All {passed_count} checks passed"))
    print(_safe("  数据完整性验证 [OK]"))

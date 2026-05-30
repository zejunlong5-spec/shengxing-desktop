from datetime import datetime, timedelta
from typing import Optional, List, Dict
from db import get_db


def add_event(title: str, date: str, time: str,
              description: str = "", category: str = "default",
              reminder: bool = True) -> int:
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT INTO events (title, description, event_date, event_time, category, reminder) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, description, date, time, category, int(reminder))
        )
        return cursor.lastrowid


def get_event_by_id(event_id: int) -> Optional[Dict]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return dict(row) if row else None


def get_all_events() -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY event_date, event_time"
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_by_date(date_str: str) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date=? ORDER BY event_time",
            (date_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_by_month(year: int, month: int) -> List[Dict]:
    prefix = f"{year:04d}-{month:02d}"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date LIKE ? ORDER BY event_date, event_time",
            (f"{prefix}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def update_event(event_id: int, **fields) -> bool:
    allowed = {"title", "description", "event_date", "event_time", "category", "reminder"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return False
    if "event_date" in updates or "event_time" in updates:
        updates["reminded"] = 0
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k}=?" for k in updates)
    values = list(updates.values()) + [event_id]
    with get_db() as conn:
        affected = conn.execute(
            f"UPDATE events SET {set_clause} WHERE id=?", values
        ).rowcount
        return affected > 0


def delete_event(event_id: int) -> bool:
    with get_db() as conn:
        affected = conn.execute("DELETE FROM events WHERE id=?", (event_id,)).rowcount
        return affected > 0


def search_events(keyword: str, date: Optional[str] = None) -> List[Dict]:
    """精确子串搜索（LIKE），供普通搜索栏使用。语音删除/修改请用 fuzzy_search_events。"""
    with get_db() as conn:
        if date:
            rows = conn.execute(
                "SELECT * FROM events WHERE event_date=? AND title LIKE ? ORDER BY event_time",
                (date, f"%{keyword}%")
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM events WHERE title LIKE ? ORDER BY event_date, event_time",
                (f"%{keyword}%",)
            ).fetchall()
        return [dict(r) for r in rows]


# ── Day3 新增：fuzzy_search_events（语音删除/修改使用）────────────────────────
def fuzzy_search_events(
    date_str: str,
    keyword: str,
    threshold: float = 0.4,
    query_time: Optional[str] = None,
) -> List[Dict]:
    """
    先按日期取当天所有事件，再用模糊匹配按标题+时间相似度筛选排序。

    相比 search_events 的 LIKE 精确子串匹配，这里使用编辑距离比较，
    能处理语音识别导致的轻微偏差：
      存储: "部门开会"  识别: "开会"  → score=1.0（子串包含满分）
      存储: "羽毛球"    识别: "羽毛"   → score≈0.8（编辑距离）
      存储: "体检"      识别: "体健"   → score≈0.67（同音字）

    参数：
        date_str   : "YYYY-MM-DD" 要搜索的日期
        keyword    : 从语音中抽取的事件标题关键词
        threshold  : 相似度阈值，低于此值的结果被过滤（默认 0.4）
        query_time : 语音中提到的时间 "HH:MM"（可选，用于时间邻近加分）

    返回：
        按相似度从高到低排列的事件列表
    """
    from utils.match_utils import FuzzyEventMatcher   # 延迟导入，避免循环依赖
    events = get_events_by_date(date_str)
    if not keyword:
        return events                  # 无关键词则返回当天全部，交前端消歧
    matched = FuzzyEventMatcher.match(events, keyword, query_time=query_time, threshold=threshold)
    return [ev for ev, _score in matched]


# ── Day1 旧版（保留供兼容，但已不推荐使用）────────────────────────────────────
def get_pending_reminders() -> List[Dict]:
    """
    ⚠️ Day1 旧版：90 秒滑动窗口，进程休眠超过窗口时会永久漏报。
    新代码请改用 get_remindable_events() + reminder.select_due()。
    保留此函数仅为向后兼容，不要在新功能中调用。
    """
    now   = datetime.now()
    start = now.strftime("%Y-%m-%d %H:%M")
    end   = (now + timedelta(seconds=90)).strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events "
            "WHERE reminder=1 AND reminded=0 "
            "AND (event_date || ' ' || event_time) >= ? "
            "AND (event_date || ' ' || event_time) <= ?",
            (start, end)
        ).fetchall()
        return [dict(r) for r in rows]


# ── Day3 新增：全量候选，由 select_due 决定是否播报 ──────────────────────────
def get_remindable_events() -> List[Dict]:
    """
    返回所有待提醒事件（reminder=1 且 reminded=0），不限时间窗口。

    为什么取全量而不用时间窗口？
    - 窗口式：进程休眠（如合盖/重启）超过窗口，事件【永久漏报】。
    - 全量 + select_due：唤醒后仍能播报未过期事件；
      过期太久的静默标记，不会"炸"出一堆历史通知。
    候选集会随 reminded=1 标记自我收敛，不会无限增长。
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE reminder=1 AND reminded=0 "
            "ORDER BY event_date, event_time"
        ).fetchall()
        return [dict(r) for r in rows]


def mark_reminded(event_id: int):
    with get_db() as conn:
        conn.execute("UPDATE events SET reminded=1 WHERE id=?", (event_id,))

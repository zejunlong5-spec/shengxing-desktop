import os
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from db import get_db

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("crud")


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


# ── Day4 新增：区间取数 ────────────────────────────────────────────

def get_events_by_range(start_date: str, end_date: str) -> List[Dict]:
    """
    取 [start_date, end_date] 闭区间内的全部事件（含跨月）。

    为什么需要它？
    - Day1 有 get_events_by_date / get_events_by_month / get_all_events，
      但"未来7天"可能横跨月底，按月取会漏；按天取要循环多次。
    - event_date 是 'YYYY-MM-DD' 文本，字典序与时间序一致，BETWEEN 可直接用。
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date BETWEEN ? AND ? "
            "ORDER BY event_date, event_time",
            (start_date, end_date),
        ).fetchall()
        return [dict(r) for r in rows]


# ═══════════════════════════════════════════════════════════════════
# ── Day4: 车站/城市表 CRUD ──────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════

def get_stations(
    station_type: Optional[str] = None,
    city: Optional[str] = None,
    keyword: Optional[str] = None,
) -> List[Dict]:
    """
    查询车站列表，支持按类型/城市/关键词过滤。
    供前端下拉选择 + 后端查电报码。
    """
    with get_db() as conn:
        sql = "SELECT * FROM stations WHERE 1=1"
        params: List[Any] = []
        if station_type:
            sql += " AND station_type = ?"
            params.append(station_type)
        if city:
            sql += " AND city = ?"
            params.append(city)
        if keyword:
            sql += " AND (station_name LIKE ? OR city LIKE ?)"
            params.extend([f"%{keyword}%", f"%{keyword}%"])
        sql += " ORDER BY priority DESC, city, station_type, station_name"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def get_stations_by_city(city: str, station_type: Optional[str] = None) -> List[Dict]:
    """查某城市的所有车站（可按类型过滤）。"""
    return get_stations(station_type=station_type, city=city)


def get_station_by_code(code: str) -> Optional[Dict]:
    """根据电报码查车站。"""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM stations WHERE station_code = ?", (code,)
        ).fetchone()
        return dict(row) if row else None


def get_station_by_name(name: str, city: Optional[str] = None) -> Optional[Dict]:
    """根据站名查车站（可选限定城市）。"""
    with get_db() as conn:
        if city:
            row = conn.execute(
                "SELECT * FROM stations WHERE station_name = ? AND city = ?",
                (name, city),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM stations WHERE station_name = ?", (name,)
            ).fetchone()
        return dict(row) if row else None


def get_cities(station_type: Optional[str] = None) -> List[str]:
    """返回所有有车站的城市列表（去重排序）。"""
    with get_db() as conn:
        sql = "SELECT DISTINCT city FROM stations"
        params: List[Any] = []
        if station_type:
            sql += " WHERE station_type = ?"
            params.append(station_type)
        sql += " ORDER BY priority DESC, city"
        rows = conn.execute(sql, params).fetchall()
        return [r["city"] for r in rows]


_STATIONS_SNAPSHOT = os.path.join(os.path.dirname(__file__), "stations_snapshot.json")

def _parse_station_entries(raw_text: str) -> List[tuple]:
    """解析 12306 station_name.js 的原始文本，返回 [(city, name, code, priority), ...]"""
    import re

    _CITY_PREFIX = [
        "北京", "上海", "广州", "深圳", "杭州", "南京", "成都", "重庆",
        "武汉", "长沙", "西安", "天津", "郑州", "济南", "青岛", "合肥",
        "厦门", "福州", "南昌", "苏州", "昆明", "贵阳", "南宁", "太原",
        "沈阳", "大连", "哈尔滨", "长春", "兰州", "银川", "西宁", "拉萨",
        "乌鲁木齐", "石家庄", "呼和浩特", "海口",
    ]
    _MAJOR = {c: 95 - i for i, c in enumerate(_CITY_PREFIX[:15])}

    entries = raw_text.split("@")
    logger.info(f"12306 raw entries: {len(entries)}")

    results = []
    seen = set()
    for entry in entries:
        parts = entry.split("|")
        if len(parts) < 3:
            continue
        name = parts[1].strip()
        code = parts[2].strip()
        if not name or not code or code in seen:
            continue
        seen.add(code)

        city = name.rstrip("站南北西东")
        for cn in _CITY_PREFIX:
            if name.startswith(cn):
                city = cn
                break
        if len(city) > 10:
            city = city[:8]

        priority = _MAJOR.get(city, 0)
        results.append((city, name, code, priority))

    return results


def _fetch_12306_stations() -> List[tuple]:
    """
    获取全量火车站数据。优先级：
      1. 实时抓取 12306 station_name.js（最新）
      2. 本地快照 stations_snapshot.json（离线兜底，提交在仓库里）

    实时抓取成功时自动更新快照文件。
    """
    import re
    import urllib.request
    import ssl
    import json as _json

    url = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js?station_version=1.9042"

    # ── 尝试实时抓取 ──
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0"
        })
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            text = resp.read().decode("utf-8")

        match = re.search(r"station_names\s*=\s*'([^']+)'", text)
        if not match:
            logger.warning("12306 station_name.js format changed, cannot parse")
        else:
            results = _parse_station_entries(match.group(1))
            logger.info(f"Parsed {len(results)} railway stations from 12306 (live)")
            # 更新本地快照（静默，失败不影响主流程）
            if results:
                try:
                    with open(_STATIONS_SNAPSHOT, "w", encoding="utf-8") as f:
                        _json.dump(results, f, ensure_ascii=False)
                    logger.info(f"stations snapshot updated: {len(results)} entries")
                except Exception as e:
                    logger.warning(f"Failed to save stations snapshot: {e}")
            return results
    except Exception as e:
        logger.warning(f"Failed to fetch 12306 station list: {e}")

    # ── 离线回退：从本地快照加载 ──
    try:
        if os.path.exists(_STATIONS_SNAPSHOT):
            with open(_STATIONS_SNAPSHOT, "r", encoding="utf-8") as f:
                data = _json.load(f)
            # 兼容旧格式（list of tuples）和新格式（list of lists）
            results = [tuple(item) for item in data]
            logger.info(f"Loaded {len(results)} stations from snapshot ({_STATIONS_SNAPSHOT})")
            return results
    except Exception as e:
        logger.warning(f"Failed to load stations snapshot: {e}")

    return []


def seed_stations():
    """
    初始化车站表（幂等）。

    数据来源（按优先级）：
      1. 12306 官方 station_name.js（全量 3000+ 火车站）
      2. metro.py _METRO_DATA（4城地铁站）
      3. travel.py STATION_MAP 补充

    已有数据（count > 100）则跳过。删库后可强制重刷。
    """
    try:
        with get_db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
            if count > 100:
                logger.info(f"stations table already seeded ({count} rows), skip")
                return
    except Exception:
        from db import init_db
        init_db()

    import json
    from agenda.travel import STATION_MAP
    from agenda.metro import _METRO_DATA

    stations_to_insert: List[tuple] = []

    # ── 1. 12306 全量火车站 ──
    rail = _fetch_12306_stations()
    for city, name, code, priority in rail:
        stations_to_insert.append((
            city, name, code, "train",
            json.dumps([]), 0, json.dumps([]), priority,
        ))

    # ── 2. STATION_MAP 补充（12306 可能未覆盖的）──
    existing_codes = {s[2] for s in stations_to_insert if s[2]}
    major = {"北京": 100, "上海": 99, "广州": 98, "深圳": 97}
    for name, (sname, scode) in STATION_MAP.items():
        if not scode or scode in existing_codes:
            continue
        city = name if len(name) <= 3 else sname[:2]
        stations_to_insert.append((
            city, sname, scode, "train",
            json.dumps([]), 1, json.dumps([]), major.get(city, 5),
        ))

    # ── 3. 地铁站 ──
    for city, data in _METRO_DATA.items():
        priority = major.get(city, 50)
        for line in data["lines"]:
            line_info = {"line": line["name"], "color": line["color"]}
            for st in line["stations"]:
                transfers = line["transfers"].get(st, [])
                stations_to_insert.append((
                    city, st, "", "metro",
                    json.dumps([line_info]), 1 if transfers else 0,
                    json.dumps(transfers), priority,
                ))

    with get_db() as conn:
        conn.executemany(
            "INSERT INTO stations (city, station_name, station_code, station_type, "
            "metro_lines, is_transfer, transfer_to, priority) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            stations_to_insert,
        )
    logger.info(f"stations seeded: {len(stations_to_insert)} total ({len(rail)} from 12306)")
    return len(stations_to_insert)


def purge_expired() -> int:
    """
    删除 event_date < 今天 的过期事件，避免死行累积拖慢全表扫描。

    只按日期判断，不按 reminded 过滤——reminded=0 但日期已过说明那天服务没跑，
    事件已过期，留着只会让 get_remindable_events() 每次都白捞。
    今天的事件不删（可能还没到时间）。
    返回删除行数。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    with get_db() as conn:
        cursor = conn.execute(
            "DELETE FROM events WHERE event_date < ?", (today,)
        )
        deleted = cursor.rowcount
        if deleted:
            logger.info(f"purge_expired: {deleted} 条过期事件已清理（{today} 之前）")
        return deleted

import os
import re
import unicodedata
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

def _pinyin_info(text: str):
    """返回 (首字母, 拼音排序键)。中文用 pypinyin，非中文取字符本身。"""
    from pypinyin import lazy_pinyin, Style
    t = (text or "").strip()
    if not t:
        return "#", ""
    key = "".join(lazy_pinyin(t, style=Style.NORMAL)).lower()
    first = t[0]
    if "\u4e00" <= first <= "\u9fff":
        ini = lazy_pinyin(first, style=Style.FIRST_LETTER)[0][:1].upper()
    elif first.isalpha():
        ini = first.upper()
    else:
        ini = "#"
    if not ini or not ("A" <= ini <= "Z"):
        ini = "#"
    return ini, key


def get_stations(
    station_type: Optional[str] = None,
    city: Optional[str] = None,
    country: Optional[str] = None,
    keyword: Optional[str] = None,
) -> List[Dict]:
    """
    查询车站列表，支持按类型/国家/城市/关键词过滤。
    供前端下拉选择 + 后端查电报码。
    """
    with get_db() as conn:
        sql = "SELECT * FROM stations WHERE 1=1"
        params: List[Any] = []
        if station_type:
            sql += " AND station_type = ?"
            params.append(station_type)
        if country:
            sql += " AND country = ?"
            params.append(country)
        if city:
            sql += " AND city = ?"
            params.append(city)
        if keyword:
            sql += " AND (station_name LIKE ? OR city LIKE ? OR station_code LIKE ? OR country LIKE ?)"
            params.extend([f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", f"%{keyword}%"])
        sql += " ORDER BY country, priority DESC, city, station_type, station_name"
        rows = conn.execute(sql, params).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["initial"], d["pinyin"] = _pinyin_info(d.get("station_name"))
            result.append(d)
        # 按首字母 → 拼音排序，便于带字母索引的下拉展示
        result.sort(key=lambda d: (d["initial"] == "#", d["initial"], d["pinyin"]))
        return result


# 不能把“库车站”里的“车站”整体删掉，否则会错误得到“库”。
# “XX车站”的泛称写法在匹配失败时再单独兜底。
_TRAIN_SUFFIX_RE = re.compile(r"(?:火车站|站)$")
_AIRPORT_SUFFIX_RE = re.compile(r"(?:国际机场|机场|国际|internationalairport|airport)$")
_CITY_SUFFIX_RE = re.compile(r"(?:市|地区|自治州|盟)$")

# 旧内置示例使用过、但已不在当前 12306 快照中的代码。保留输入兼容，
# 查询时映射到现行代码，避免旧记录导致查票失败。
_STATION_CODE_ALIASES = {
    "NJN": "NJH",  # 南京站（现官方快照站名“南京”）
    "SUH": "SZH",  # 苏州站（现官方快照站名“苏州”）
}


def _normalize_station_identity(value: str) -> str:
    """只统一空白、标点和全半角，保留“站/机场/国际”等原始后缀。"""
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    return re.sub(r"[\s·•・,，。.\-—_/\\()（）\[\]【】]+", "", text)


def _normalize_city_text(value: str) -> str:
    """只统一城市行政写法，不能去掉“站/机场”，否则“南京站”会变成南京市。"""
    return _CITY_SUFFIX_RE.sub("", _normalize_station_identity(value))


def _normalize_station_text(value: str, station_type: Optional[str] = None) -> str:
    """统一站点/城市写法中的空白、标点和常见行政/交通后缀。

    只去除结尾的通用后缀，不删除“南/北/东/西”或机场专名，避免把
    “武汉东”变成“武汉”、把“成都天府”变成“成都”。
    """
    text = _normalize_station_identity(value)
    if station_type == "train":
        text = _TRAIN_SUFFIX_RE.sub("", text)
    elif station_type == "airport":
        text = _AIRPORT_SUFFIX_RE.sub("", text)
    return _normalize_city_text(text)


def _station_candidates(rows: List[Dict], name: str, station_type: str) -> List[Dict]:
    """在已限定类型/国家的站点集合中做确定性匹配。

    优先级：代码 → 标准全名 → 去通用后缀全名 → 城市+站名 → 唯一专名包含。
    任何一步出现多个候选都保留全部，交由上层要求补充城市，不随意取第一条。
    """
    raw = unicodedata.normalize("NFKC", str(name or "")).strip()
    if not raw:
        return []

    code = raw.upper()
    code_matches = [r for r in rows if str(r.get("station_code") or "").upper() == code]
    if code_matches:
        return code_matches

    identity = _normalize_station_identity(raw)
    exact_identity = [r for r in rows if identity == _normalize_station_identity(r.get("station_name"))]
    if exact_identity:
        return exact_identity

    target = _normalize_station_text(raw, station_type)
    if not target:
        return []

    def normalized(row: Dict) -> str:
        return _normalize_station_text(row.get("station_name"), station_type)

    def city_norm(row: Dict) -> str:
        return _normalize_city_text(row.get("city"))

    # 去通用后缀后的完整叫法：“武汉天河机场”→“武汉天河”，
    # “上海虹桥火车站”→“上海虹桥”。
    exact = [r for r in rows if target == normalized(r)]
    if exact:
        return exact

    # 城市 + 站名（跨城市数据里可能存在同名站）
    qualified = []
    for row in rows:
        c, n = city_norm(row), normalized(row)
        if c and n and target in {c + n, n + c}:
            qualified.append(row)
    if qualified:
        return qualified

    # 输入已含城市时，允许“城市+专名”与标准全名互有长短，例如
    # “成都天府”对应“成都天府国际机场”，“上海虹桥火车站”对应“上海虹桥”。
    city_scoped = []
    for row in rows:
        c, n = city_norm(row), normalized(row)
        if not c or c not in target or not n:
            continue
        short_name = n[len(c):] if n.startswith(c) else n
        if len(short_name) >= 2 and (target in n or n in target or target.endswith(short_name)):
            city_scoped.append(row)
    if city_scoped:
        # 若同时命中多个（例如“武汉”是城市，不应在这里返回所有站），
        # 只在输入确实包含具体专名时采用；纯城市名由城市查询分支处理。
        return city_scoped

    # “北京车站/武汉车站”等泛称：仅当去掉“车站”后能精确匹配唯一站名时兜底。
    if raw.endswith("车站") and len(raw) > 2:
        generic_target = _normalize_station_text(raw[:-2], station_type)
        generic_exact = [r for r in rows if generic_target == normalized(r)]
        if generic_exact:
            return generic_exact

    # 只剩“天河”“虹桥”等专名时，只匹配去掉城市前缀后的完整专名，
    # 或完整标准名的后缀。不能用任意前缀包含：例如“东京”不能因此
    # 误选“东京城”，“武汉天河”则仍可命中“武汉天河国际机场”。
    unique_name = []
    for row in rows:
        n, c = normalized(row), city_norm(row)
        if len(target) < 2 or not n:
            continue
        short_name = n[len(c):] if c and n.startswith(c) else n
        if target == short_name or n.endswith(target):
            unique_name.append(row)
    return unique_name


def _station_city(row: Dict) -> str:
    """返回站点所属城市；兼容历史数据把“南京站”误填进 city 的情况。"""
    city = str(row.get("city") or "").strip()
    name = str(row.get("station_name") or "").strip()
    if not city:
        return ""
    if not _TRAIN_SUFFIX_RE.search(_normalize_station_identity(city)):
        return city

    # 例如旧补充记录 city=南京站、station_name=南京、code=NJN。
    # 同代码的 12306 正常记录若存在，优先使用它的城市字段。
    code = str(row.get("station_code") or "")
    if code:
        with get_db() as conn:
            other = conn.execute(
                "SELECT city FROM stations WHERE station_code=? "
                "AND city NOT LIKE '%站' AND TRIM(city)<>'' LIMIT 1",
                (code,),
            ).fetchone()
        if other and other["city"]:
            return str(other["city"])

    stripped = _TRAIN_SUFFIX_RE.sub("", city)
    return _normalize_city_text(stripped) or city


def _default_city_station(city_rows: List[Dict], raw: str, station_type: str) -> Dict:
    """城市输入的默认站：热门城市用原枢纽，其他城市优先同名主站/高优先级站。"""
    selected = dict(city_rows[0])
    if station_type == "train":
        try:
            from agenda.travel import STATION_MAP
            city = selected.get("city") or raw
            mapped = STATION_MAP.get(raw) or STATION_MAP.get(city)
            if mapped and mapped[1]:
                match = next(
                    (r for r in city_rows
                     if str(r.get("station_code") or "").upper() == mapped[1].upper()
                     or r.get("station_name") == mapped[0]),
                    None,
                )
                if match:
                    selected = dict(match)
                else:
                    selected.update({"station_name": mapped[0], "station_code": mapped[1]})
                return selected
        except Exception:
            pass
        city = selected.get("city") or raw
        same_name = next((r for r in city_rows if r.get("station_name") == city), None)
        if same_name:
            return dict(same_name)
        return dict(max(city_rows, key=lambda r: int(r.get("priority") or 0)))
    return selected


def resolve_station_query(
    name: str,
    station_type: str = "train",
    country: Optional[str] = None,
    city: Optional[str] = None,
) -> Dict[str, Any]:
    """把用户输入解析为城市、具体站点或需消歧的候选。

    返回：
      status=city       输入是城市，candidates 为该城市全部站点；selected 为默认站
      status=station    唯一具体站点，selected 即该站
      status=ambiguous  有多个候选，candidates 可供用户补充城市/国家
      status=not_found  数据库无可靠匹配
    """
    raw = str(name or "").strip()
    if not raw:
        return {"status": "not_found", "query": raw, "selected": None, "candidates": []}

    identity = _normalize_station_identity(raw)
    explicit_station = (
        (station_type == "train" and bool(_TRAIN_SUFFIX_RE.search(identity)))
        or (station_type == "airport" and bool(_AIRPORT_SUFFIX_RE.search(identity)))
    )

    # 先查城市精确名/带“市”的写法。城市查询保留全部站点，不能把
    # “成都市”误当成某个具体机场或车站；但“南京站/天河机场”是具体站点，
    # 即使历史数据把它误填进 city，也不能优先按城市返回。
    if not city and not explicit_station:
        city_rows = get_stations_by_city_name(raw, station_type=station_type, country=country)
        if not city_rows and country:
            city_rows = get_stations_by_city_name(raw, station_type=station_type)
        if city_rows:
            for row in city_rows:
                row["city"] = _station_city(row)
            return {
                "status": "city", "query": raw,
                "selected": _default_city_station(city_rows, raw, station_type),
                "candidates": city_rows,
            }

    rows = get_stations(station_type=station_type, country=country, city=city)
    candidates = _station_candidates(rows, raw, station_type)
    if not candidates and country and not city:
        # 前端国家下拉可能停留在中国，但语音说了国外城市。限定范围无结果时
        # 做一次全球精确解析；若全球有多个重名站，仍返回 ambiguous 让用户选择。
        global_rows = get_stations(station_type=station_type)
        global_candidates = _station_candidates(global_rows, raw, station_type)
        if global_candidates:
            rows, candidates = global_rows, global_candidates
    # 同一物理站可能同时存在官方代码和旧内置代码。把旧代码归一到现行代码，
    # 并优先保留城市字段正常的 12306 记录。
    normalized_by_code: Dict[str, Dict] = {}
    for row in candidates:
        row = dict(row)
        original_code = str(row.get("station_code") or "").upper()
        canonical_code = _STATION_CODE_ALIASES.get(original_code, original_code)
        if canonical_code != original_code:
            canonical = next(
                (r for r in rows
                 if str(r.get("station_code") or "").upper() == canonical_code),
                None,
            )
            if canonical:
                row = dict(canonical)
        row["station_code"] = canonical_code
        row["city"] = _station_city(row)
        key = row["station_code"] or str(row.get("id") or row.get("station_name"))
        old = normalized_by_code.get(key)
        if old is None or (
            _TRAIN_SUFFIX_RE.search(_normalize_station_identity(old.get("city")))
            and not _TRAIN_SUFFIX_RE.search(_normalize_station_identity(row.get("city")))
        ):
            normalized_by_code[key] = row
    candidates = list(normalized_by_code.values())

    if len(candidates) == 1:
        return {"status": "station", "query": raw, "selected": candidates[0], "candidates": candidates}
    if len(candidates) > 1:
        return {"status": "ambiguous", "query": raw, "selected": None, "candidates": candidates[:50]}
    return {"status": "not_found", "query": raw, "selected": None, "candidates": []}


def get_stations_by_city_name(
    city: str,
    station_type: Optional[str] = None,
    country: Optional[str] = None,
) -> List[Dict]:
    """按城市标准名查询，兼容“武汉市”等行政后缀，但不做模糊包含。"""
    rows = get_stations(station_type=station_type, country=country, city=city)
    if rows:
        return rows
    target = _normalize_city_text(city)
    if not target:
        return []
    all_rows = get_stations(station_type=station_type, country=country)
    return [r for r in all_rows if _normalize_city_text(r.get("city")) == target]


def get_stations_by_city(city: str, station_type: Optional[str] = None,
                         country: Optional[str] = None) -> List[Dict]:
    """查某城市全部车站；具体站名/机场名/代码也可直接查询。

    城市名返回该城市全部站点；若不是城市，则按具体站点匹配。多个重名
    候选全部返回，由调用方消歧，不能静默取第一条。
    """
    rows = get_stations_by_city_name(city, station_type=station_type, country=country)
    if rows:
        return rows
    if station_type not in {"train", "airport"}:
        return []
    rows = get_stations(station_type=station_type, country=country)
    return _station_candidates(rows, city, station_type)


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


def _usable_station_cond(station_type: Optional[str], alias: str = "") -> str:
    """「可被选中」的站点过滤条件，保证下拉里不会出现选了却查不到数据的条目。

    - 国家 / 城市 / 站名都非空
    - 火车站必须有电报码（12306 查询依赖 station_code）
    - 机场允许没有 IATA 三字码的通用/小型机场录入；在线航班查询时
      再由航班接口明确提示“无可用三字码”，不能因此从城市/机场下拉消失。
    地铁站不强制电报码。
    """
    p = f"{alias}." if alias else ""
    cond = (
        f"{p}country IS NOT NULL AND TRIM({p}country) <> '' "
        f"AND {p}city IS NOT NULL AND TRIM({p}city) <> '' "
        f"AND {p}station_name IS NOT NULL AND TRIM({p}station_name) <> ''"
    )
    if station_type == "train":
        cond += f" AND {p}station_code IS NOT NULL AND TRIM({p}station_code) <> ''"
    return cond


def get_cities(station_type: Optional[str] = None,
               country: Optional[str] = None) -> List[Dict]:
    """返回有车站/机场的城市（可按国家过滤），按首字母+拼音排序，附带 initial。

    只统计可用站点，避免城市下拉出现「点进去没有车站」的条目。
    """
    with get_db() as conn:
        sql = f"SELECT city, country, COUNT(*) AS cnt FROM stations WHERE {_usable_station_cond(station_type)}"
        params: List[Any] = []
        if station_type:
            sql += " AND station_type = ?"
            params.append(station_type)
        if country:
            sql += " AND country = ?"
            params.append(country)
        sql += " GROUP BY city, country"
        rows = conn.execute(sql, params).fetchall()

    seen = {}
    for r in rows:
        name = r["city"]
        if name and station_type == "train":
            # 兼容旧内置表把“南京站/苏州站”写进 city 的脏数据，避免城市下拉重复。
            name = _normalize_city_text(_TRAIN_SUFFIX_RE.sub("", name))
        if name and name not in seen:
            ini, py = _pinyin_info(name)
            seen[name] = {"name": name, "country": r["country"],
                          "count": r["cnt"], "initial": ini, "pinyin": py}
        elif name in seen:
            seen[name]["count"] += r["cnt"]
    result = list(seen.values())
    result.sort(key=lambda d: (d["initial"] == "#", d["initial"], d["pinyin"]))
    return result


def get_countries(station_type: Optional[str] = None) -> List[Dict]:
    """返回有车站/机场的国家列表（含可用站点数），中国排第一，其余按拼音排序。

    只有「至少含一个可用站点」的国家才会出现在下拉里，
    避免出现选了却没有车站/机场可选的国家。
    """
    with get_db() as conn:
        sql = f"SELECT country, COUNT(*) AS cnt FROM stations WHERE {_usable_station_cond(station_type)}"
        params: List[Any] = []
        if station_type:
            sql += " AND station_type = ?"
            params.append(station_type)
        sql += " GROUP BY country"
        rows = conn.execute(sql, params).fetchall()

    result = []
    for r in rows:
        name = r["country"]
        ini, py = _pinyin_info(name)
        result.append({"name": name, "count": r["cnt"], "initial": ini, "pinyin": py})
    # 中国置顶，其余按首字母/拼音
    result.sort(key=lambda d: (d["name"] != "中国", d["initial"] == "#", d["initial"], d["pinyin"]))
    return result


_STATIONS_SNAPSHOT = os.path.join(os.path.dirname(__file__), "stations_snapshot.json")

def _normalize_city(name: str) -> str:
    """无城市字段时的兜底：去掉末尾的“站/南/北/西/东”等修饰。"""
    city = name.strip()
    for suf in ("站", "南", "北", "西", "东"):
        if city.endswith(suf) and len(city) > len(suf) + 1:
            city = city[: -len(suf)]
            break
    return city[:12]


def _parse_station_entries(raw_text: str) -> List[tuple]:
    """解析 12306 station_name.js 的原始文本，返回 [(city, name, code, priority), ...]

    12306 每行格式（以 | 分隔）：
        0 简拼  1 站名  2 电报码  3 拼音  4 简拼  5 序号  6 拼音序  7 城市名 ...
    第 8 列（索引 7）就是所属城市，例如“北京北”的该列是“北京”。
    以前没用这一列、改用站名截取，导致出现“一面坡”之类的假城市。
    """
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

        # 城市优先取 12306 自带的第 8 列，缺失时才用站名兜底
        city = parts[7].strip() if len(parts) >= 8 else ""
        if not city:
            city = _normalize_city(name)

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


_AIRPORTS_SNAPSHOT = os.path.join(os.path.dirname(__file__), "airports_snapshot.json")

# 民航局「民用航空预先飞行计划管理系统」机场库（官方中文全称/三字码）
_CAAC_API = "https://pre-flight.cn/WebHome/GetAirportShow"
_CAAC_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0",
    "Referer": "https://pre-flight.cn/WebHome/AirportInfoShow",
    "X-Requested-With": "XMLHttpRequest",
}

# 已关闭/停用的机场（民航局库可能仍有滞后记录，按代码永久排除）
_AIRPORT_EXCLUDE_CODES = {"HET"}  # 呼和浩特白塔国际机场，已关闭

_AIRPORT_MAJOR = {
    "北京": 100, "上海": 99, "广州": 98, "深圳": 97, "成都": 96, "重庆": 95,
    "杭州": 94, "西安": 93, "昆明": 92, "南京": 91, "武汉": 90, "长沙": 89,
    "郑州": 88, "青岛": 87, "厦门": 86, "天津": 85, "乌鲁木齐": 84, "哈尔滨": 83,
    "沈阳": 82, "大连": 81, "海口": 80, "三亚": 79, "贵阳": 78, "福州": 77,
    "济南": 76, "南宁": 75, "兰州": 74, "太原": 73, "南昌": 72, "合肥": 71,
    "宁波": 70, "珠海": 69, "拉萨": 68, "呼和浩特": 67, "银川": 66, "西宁": 65,
    "石家庄": 64, "长春": 63, "温州": 62, "无锡": 61, "桂林": 60, "台北": 59,
    "香港": 58, "澳门": 57,
}


def _save_snapshot(path: str, rows: List[tuple]) -> None:
    import json as _json
    try:
        with open(path, "w", encoding="utf-8") as f:
            _json.dump(rows, f, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"Failed to save snapshot {path}: {e}")


def _load_snapshot(path: str) -> List[tuple]:
    import json as _json
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = _json.load(f)
            return [tuple(item) for item in data]
    except Exception as e:
        logger.warning(f"Failed to load snapshot {path}: {e}")
    return []


# ── 国家 → 中文名映射（ISO 3166-1 alpha-2）──
# 中国（含港澳台）在分组时统一归入「中国」；其余国家用中文常用名，未命中则回退到代码本身。
_CHINA_ISO = {"CN", "HK", "MO", "TW"}
_COUNTRY_NAMES_ZH = {
    "AE": "阿联酋", "AF": "阿富汗", "AG": "安提瓜和巴布达", "AI": "安圭拉",
    "AL": "阿尔巴尼亚", "AM": "亚美尼亚", "AO": "安哥拉", "AR": "阿根廷",
    "AS": "美属萨摩亚", "AT": "奥地利", "AU": "澳大利亚", "AW": "阿鲁巴",
    "AZ": "阿塞拜疆", "BA": "波黑", "BB": "巴巴多斯", "BD": "孟加拉国",
    "BE": "比利时", "BF": "布基纳法索", "BG": "保加利亚", "BH": "巴林",
    "BI": "布隆迪", "BJ": "贝宁", "BL": "圣巴泰勒米", "BM": "百慕大",
    "BN": "文莱", "BO": "玻利维亚", "BQ": "荷兰加勒比区", "BR": "巴西",
    "BS": "巴哈马", "BT": "不丹", "BW": "博茨瓦纳", "BY": "白俄罗斯",
    "BZ": "伯利兹", "CA": "加拿大", "CC": "科科斯群岛", "CD": "刚果(金)",
    "CF": "中非", "CG": "刚果(布)", "CH": "瑞士", "CI": "科特迪瓦",
    "CK": "库克群岛", "CL": "智利", "CM": "喀麦隆", "CN": "中国",
    "CO": "哥伦比亚", "CR": "哥斯达黎加", "CU": "古巴", "CV": "佛得角",
    "CW": "库拉索", "CX": "圣诞岛", "CY": "塞浦路斯", "CZ": "捷克",
    "DE": "德国", "DJ": "吉布提", "DK": "丹麦", "DM": "多米尼克",
    "DO": "多米尼加", "DZ": "阿尔及利亚", "EC": "厄瓜多尔", "EE": "爱沙尼亚",
    "EG": "埃及", "EH": "西撒哈拉", "ER": "厄立特里亚", "ES": "西班牙",
    "ET": "埃塞俄比亚", "FI": "芬兰", "FJ": "斐济", "FK": "福克兰群岛",
    "FM": "密克罗尼西亚", "FO": "法罗群岛", "FR": "法国", "GA": "加蓬",
    "GB": "英国", "GD": "格林纳达", "GE": "格鲁吉亚", "GF": "法属圭亚那",
    "GG": "根西", "GH": "加纳", "GI": "直布罗陀", "GL": "格陵兰",
    "GM": "冈比亚", "GN": "几内亚", "GP": "瓜德罗普", "GQ": "赤道几内亚",
    "GR": "希腊", "GT": "危地马拉", "GU": "关岛", "GW": "几内亚比绍",
    "GY": "圭亚那", "HK": "中国香港", "HN": "洪都拉斯", "HR": "克罗地亚",
    "HT": "海地", "HU": "匈牙利", "ID": "印度尼西亚", "IE": "爱尔兰",
    "IL": "以色列", "IM": "马恩岛", "IN": "印度", "IQ": "伊拉克",
    "IR": "伊朗", "IS": "冰岛", "IT": "意大利", "JE": "泽西",
    "JM": "牙买加", "JO": "约旦", "JP": "日本", "KE": "肯尼亚",
    "KG": "吉尔吉斯斯坦", "KH": "柬埔寨", "KI": "基里巴斯", "KM": "科摩罗",
    "KN": "圣基茨和尼维斯", "KP": "朝鲜", "KR": "韩国", "KW": "科威特",
    "KY": "开曼群岛", "KZ": "哈萨克斯坦", "LA": "老挝", "LB": "黎巴嫩",
    "LC": "圣卢西亚", "LK": "斯里兰卡", "LR": "利比里亚", "LS": "莱索托",
    "LT": "立陶宛", "LU": "卢森堡", "LV": "拉脱维亚", "LY": "利比亚",
    "MA": "摩洛哥", "MD": "摩尔多瓦", "ME": "黑山", "MF": "圣马丁",
    "MG": "马达加斯加", "MH": "马绍尔群岛", "MK": "北马其顿", "ML": "马里",
    "MM": "缅甸", "MN": "蒙古", "MO": "中国澳门", "MP": "北马里亚纳群岛",
    "MQ": "马提尼克", "MR": "毛里塔尼亚", "MS": "蒙特塞拉特", "MT": "马耳他",
    "MU": "毛里求斯", "MV": "马尔代夫", "MW": "马拉维", "MX": "墨西哥",
    "MY": "马来西亚", "MZ": "莫桑比克", "NA": "纳米比亚", "NC": "新喀里多尼亚",
    "NE": "尼日尔", "NF": "诺福克岛", "NG": "尼日利亚", "NI": "尼加拉瓜",
    "NL": "荷兰", "NO": "挪威", "NP": "尼泊尔", "NR": "瑙鲁",
    "NU": "纽埃", "NZ": "新西兰", "OM": "阿曼", "PA": "巴拿马",
    "PE": "秘鲁", "PF": "法属波利尼西亚", "PG": "巴布亚新几内亚", "PH": "菲律宾",
    "PK": "巴基斯坦", "PL": "波兰", "PM": "圣皮埃尔和密克隆", "PR": "波多黎各",
    "PT": "葡萄牙", "PW": "帕劳", "PY": "巴拉圭", "QA": "卡塔尔",
    "RE": "留尼汪", "RO": "罗马尼亚", "RS": "塞尔维亚", "RU": "俄罗斯",
    "RW": "卢旺达", "SA": "沙特阿拉伯", "SB": "所罗门群岛", "SC": "塞舌尔",
    "SD": "苏丹", "SE": "瑞典", "SG": "新加坡", "SH": "圣赫勒拿",
    "SI": "斯洛文尼亚", "SK": "斯洛伐克", "SL": "塞拉利昂", "SN": "塞内加尔",
    "SO": "索马里", "SR": "苏里南", "SS": "南苏丹", "ST": "圣多美和普林西比",
    "SV": "萨尔瓦多", "SX": "荷属圣马丁", "SY": "叙利亚", "SZ": "斯威士兰",
    "TC": "特克斯和凯科斯群岛", "TD": "乍得", "TG": "多哥", "TH": "泰国",
    "TJ": "塔吉克斯坦", "TL": "东帝汶", "TM": "土库曼斯坦", "TN": "突尼斯",
    "TO": "汤加", "TR": "土耳其", "TT": "特立尼达和多巴哥", "TV": "图瓦卢",
    "TW": "中国台湾", "TZ": "坦桑尼亚", "UG": "乌干达", "UM": "美国本土外小岛屿",
    "US": "美国", "UY": "乌拉圭", "UZ": "乌兹别克斯坦", "VC": "圣文森特和格林纳丁斯",
    "VE": "委内瑞拉", "VG": "英属维尔京群岛", "VI": "美属维尔京群岛", "VN": "越南",
    "VU": "瓦努阿图", "WF": "瓦利斯和富图纳", "WS": "萨摩亚", "XK": "科索沃",
    "YE": "也门", "YT": "马约特", "ZA": "南非", "ZM": "赞比亚", "ZW": "津巴布韦",
}


def _iso_country_name(iso: str) -> str:
    """ISO 国家代码 → 界面展示用国家名。中国/港澳台统一归入「中国」。"""
    code = (iso or "").upper()
    if not code:
        return "其他"
    if code in _CHINA_ISO:
        return "中国"
    return _COUNTRY_NAMES_ZH.get(code, code)


# 12306 收录的境外火车站（国际联运）：电报码 → 国家。
# 目前 12306 只含中老铁路的老挝段车站；其余全部视为中国。
# 未来若 12306 增加其它国际联运站（如平壤、莫斯科），在此补录即可。
_TRAIN_FOREIGN_CODES = {
    "YTM": "老挝",   # 万象
    "VBM": "老挝",   # 磨丁
    "VJM": "老挝",   # 琅勃拉邦
    "VOM": "老挝",   # 万荣
}


def _train_country(city: str, name: str, code: str) -> str:
    """根据 12306 站点信息推导所属国家。"""
    c = (code or "").upper()
    if c in _TRAIN_FOREIGN_CODES:
        return _TRAIN_FOREIGN_CODES[c]
    if (city or "").startswith("老挝"):
        return "老挝"
    return "中国"


def _is_china_airport(four: str) -> bool:
    """
    ICAO 四字码判断中国机场。

    中国（大陆）使用的 Z 段前缀只有 ZB/ZG/ZH/ZJ/ZL/ZP/ZS/ZU/ZW/ZY；
    ZM（蒙古）、ZK（朝鲜）同属 Z 开头但不属于中国，必须排除。
    另含 VHHH/VMMC（港澳）与 RC*（台湾）。
    """
    fc = (four or "").upper()
    if not fc:
        return False
    if fc in ("VHHH", "VMMC") or fc.startswith("RC"):
        return True
    return fc[:2] in ("ZB", "ZG", "ZH", "ZJ", "ZL", "ZP", "ZS", "ZU", "ZW", "ZY")


def _airport_city(name: str, short: str) -> str:
    """从“城市/专名”简称或全称里提取城市，例如 长沙/黄花 → 长沙。"""
    s = (short or "").strip()
    if s:
        if "/" in s:
            city = s.split("/")[0].strip()
            if city:
                return city
        if s.endswith("机场"):
            s = s[:-2]
        if s:
            return s[:12]
    n = (name or "").strip()
    for suf in ("国际机场", "机场"):
        if n.endswith(suf):
            n = n[: -len(suf)]
            break
    return n[:12] if n else "其他"


def _airport_display_name(name: str) -> str:
    """规范化机场名：保证是“XX机场”形式，例如 红河/蒙自 → 红河蒙自机场。"""
    n = (name or "").strip()
    if not n:
        return n
    if "/" in n:
        parts = [p.strip() for p in n.split("/") if p.strip()]
        n = "".join(parts)
    if not n.endswith("机场"):
        n += "机场"
    return n


def _fetch_caac_airports() -> List[tuple]:
    """拉取民航局全国机场（含港澳台），返回 [(city, name, code, priority)]。"""
    import urllib.request
    import urllib.parse
    import ssl
    import json as _json

    ctx = ssl.create_default_context()
    results, seen = [], set()
    try:
        page, rows, total = 1, 200, 0
        while page <= 20:
            body = urllib.parse.urlencode({
                "page": page, "rows": rows, "pageSize": 0, "AllPage": 0,
                "THREE_CODE": "", "FOUR_CODE": "",
            }).encode()
            req = urllib.request.Request(_CAAC_API, data=body, headers=_CAAC_HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
                items = _json.loads(resp.read().decode("utf-8", "ignore"))
            if not items:
                break
            total += len(items)
            for it in items:
                four = (it.get("FOUR_CODE") or "").strip()
                if not _is_china_airport(four):
                    continue
                raw_name = (it.get("CH_NAME") or "").strip()
                if not raw_name:
                    continue
                name = _airport_display_name(raw_name)
                code = (it.get("THREE_CODE") or "").strip() or four
                if code in seen or code in _AIRPORT_EXCLUDE_CODES or four in _AIRPORT_EXCLUDE_CODES:
                    continue
                seen.add(code)
                city = _airport_city(raw_name, it.get("CH_NAME_SHORT") or "")
                results.append((city, name, code, _AIRPORT_MAJOR.get(city, 10)))
            if len(items) < rows:
                break
            page += 1
        logger.info(f"CAAC airports: fetched {total}, china {len(results)}")
        if results:
            _save_snapshot(_AIRPORTS_SNAPSHOT, results)
            return results
    except Exception as e:
        logger.warning(f"Failed to fetch CAAC airports: {e}")

    cached = _load_snapshot(_AIRPORTS_SNAPSHOT)
    if cached:
        logger.info(f"Loaded {len(cached)} airports from snapshot")
    return cached


_GLOBAL_AIRPORTS_SNAPSHOT = os.path.join(os.path.dirname(__file__), "global_airports_snapshot.json")
# OurAirports 开放数据：全球机场（含中大型 + 定期商业航班）。官方托管在 GitHub Pages，稳定可达。
_OURAIRPORTS_URLS = [
    "https://davidmegginson.github.io/ourairports-data/airports.csv",
    "https://ourairports.com/data/airports.csv",
]


def _fetch_global_airports() -> List[tuple]:
    """
    拉取全球机场（OurAirports 开放数据），返回 [(country, city, name, code, priority)]。

    仅保留 medium_airport / large_airport 且 scheduled_service=yes 的机场（约 3000+，覆盖 200+ 国家），
    中国（含港澳台）已由民航局 CAAC 数据覆盖且中文名更准，这里跳过以避免重复。
    离线回退：global_airports_snapshot.json。
    """
    import urllib.request
    import ssl
    import csv
    import io

    ctx = ssl.create_default_context()
    raw = None
    last_err = None
    for url in _OURAIRPORTS_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
                raw = resp.read().decode("utf-8", "ignore")
            if raw:
                break
        except Exception as e:
            last_err = e
            logger.warning(f"OurAirports fetch failed ({url}): {e}")

    if raw:
        results, seen = [], set()
        try:
            for row in csv.DictReader(io.StringIO(raw)):
                if row.get("type") not in ("medium_airport", "large_airport"):
                    continue
                if row.get("scheduled_service") != "yes":
                    continue
                iso = (row.get("iso_country") or "").upper()
                if iso in _CHINA_ISO:   # 中国由 CAAC 覆盖，跳过
                    continue
                name = (row.get("name") or "").strip()
                city = (row.get("municipality") or "").strip() or name
                if not name:
                    continue
                code = (row.get("iata_code") or row.get("icao_code") or row.get("ident") or "").strip()
                if not code or code in seen:
                    continue
                seen.add(code)
                country = _iso_country_name(iso)
                priority = 20 if row.get("type") == "large_airport" else 10
                results.append((country, city[:32], name, code, priority))
        except Exception as e:
            logger.warning(f"Failed to parse OurAirports CSV: {e}")
        logger.info(f"OurAirports global airports: {len(results)} (non-China, scheduled)")
        if results:
            _save_snapshot(_GLOBAL_AIRPORTS_SNAPSHOT, results)
            return results

    if last_err:
        logger.warning(f"All OurAirports sources failed, using snapshot: {last_err}")
    cached = _load_snapshot(_GLOBAL_AIRPORTS_SNAPSHOT)
    if cached:
        logger.info(f"Loaded {len(cached)} global airports from snapshot")
    return cached


_REFRESH_INTERVAL_HOURS = 24


def _meta_get(key: str) -> Optional[str]:
    try:
        with get_db() as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
            return row["value"] if row else None
    except Exception:
        return None


def _meta_set(key: str, value: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO app_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
    except Exception as e:
        logger.warning(f"Failed to write meta {key}: {e}")


def _needs_refresh() -> bool:
    last = _meta_get("stations_refreshed_at")
    if not last:
        return True
    try:
        elapsed = datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return True
    return elapsed.total_seconds() >= _REFRESH_INTERVAL_HOURS * 3600


def refresh_stations(force: bool = False) -> int:
    """
    重新抓取并整表重建车站/机场数据（幂等，可被手动接口调用）。

    数据来源：
      1. 12306 station_name.js —— 全国火车站/高铁站（含城市字段）
      2. travel.STATION_MAP   —— 少量补充
      3. 民航局机场库          —— 全国机场（含港澳台）
      4. metro._METRO_DATA    —— 地铁站
    """
    if not force and not _needs_refresh():
        return 0

    import json
    from agenda.travel import STATION_MAP
    from agenda.metro import _METRO_DATA

    # 每行 9 列：(city, station_name, station_code, station_type,
    #            metro_lines, is_transfer, transfer_to, priority, country)
    rows: List[tuple] = []

    # ── 1. 12306 全量火车站（推导国家：中国为主体，含中老铁路等境外站）──
    rail = _fetch_12306_stations()
    for city, name, code, priority in rail:
        country = _train_country(city, name, code)
        rows.append((city, name, code, "train", json.dumps([]), 0, json.dumps([]), priority, country))

    # ── 2. STATION_MAP 补充（均为中国境内）──
    existing_codes = {r[2] for r in rows if r[2]}
    for name, (sname, scode) in STATION_MAP.items():
        if not scode or scode in existing_codes:
            continue
        # “南京站/苏州站”等具体站键不能直接当城市；城市统一取城市级键。
        city = name if not name.endswith("站") else ""
        if not city:
            city = next((c for c, (n, _) in STATION_MAP.items()
                         if not c.endswith("站") and n == sname), "")
        if not city:
            city = sname
        rows.append((city, sname, scode, "train", json.dumps([]), 1, json.dumps([]),
                     100 if city in ("北京", "上海", "广州", "深圳") else 5, "中国"))

    # ── 3a. 中国机场（民航局 CAAC，含港澳台，中文名最准）──
    airports = _fetch_caac_airports()
    for city, name, code, priority in airports:
        rows.append((city, name, code, "airport", json.dumps([]), 0, json.dumps([]), priority, "中国"))

    # ── 3b. 全球机场（OurAirports，按国家分组，已自动排除中国）──
    global_airports = _fetch_global_airports()
    for country, city, name, code, priority in global_airports:
        # 避免与中国机场三字码撞码（理论上不会，中国已跳过；保险去重）
        if code in existing_codes:
            continue
        rows.append((city, name, code, "airport", json.dumps([]), 0, json.dumps([]), priority, country))

    # ── 4. 地铁站（中国境内）──
    for city, data in _METRO_DATA.items():
        for line in data["lines"]:
            line_info = {"line": line["name"], "color": line["color"]}
            for st in line["stations"]:
                transfers = line["transfers"].get(st, [])
                rows.append((city, st, "", "metro", json.dumps([line_info]),
                             1 if transfers else 0, json.dumps(transfers), 50, "中国"))

    if not rows:
        logger.warning("refresh_stations: 数据源均不可用，保留现有数据")
        return 0

    with get_db() as conn:
        conn.execute("DELETE FROM stations")
        conn.executemany(
            "INSERT INTO stations (city, station_name, station_code, station_type, "
            "metro_lines, is_transfer, transfer_to, priority, country) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    _meta_set("stations_refreshed_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    try:
        import intent
        intent._KNOWN_PLACES_CACHE = None
    except Exception:
        pass

    counts: Dict[str, int] = {}
    country_counts: Dict[str, int] = {}
    for r in rows:
        counts[r[3]] = counts.get(r[3], 0) + 1
        country_counts[r[8]] = country_counts.get(r[8], 0) + 1
    top_countries = sorted(country_counts.items(), key=lambda x: -x[1])[:6]
    logger.info(f"stations refreshed: {len(rows)} rows {counts} | top countries {top_countries}")
    return len(rows)


def seed_stations(force: bool = False) -> int:
    """
    启动时调用：数据缺失、没有机场、或超过 24 小时未刷新时重建；否则跳过。
    """
    try:
        with get_db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
            has_airport = conn.execute(
                "SELECT COUNT(*) FROM stations WHERE station_type='airport'"
            ).fetchone()[0]
    except Exception:
        from db import init_db
        init_db()
        count, has_airport = 0, 0

    if count > 100 and has_airport > 0 and not force and not _needs_refresh():
        logger.info(f"stations 已就绪（{count} 行），跳过刷新")
        return 0
    return refresh_stations(force=True)


def purge_expired() -> int:
    """
    清理过期事件，避免死行累积拖慢全表扫描。

    保留期由环境变量 EVENT_RETENTION_DAYS 控制，默认 3650 天（约 10 年），
    即默认几乎不自动删除——避免每次后端启动就把昨天及更早的日程清空（此前的
    "event_date < 今天" 策略会在反复重启 / 重新打包后吞掉用户数据）。
    如需激进清理，设置 EVENT_RETENTION_DAYS=0 即恢复"只留今天"的旧行为。
    返回删除行数。
    """
    try:
        retention_days = int(os.getenv("EVENT_RETENTION_DAYS", "3650"))
    except ValueError:
        retention_days = 3650
    cutoff = (datetime.now() - timedelta(days=retention_days)).strftime("%Y-%m-%d")
    with get_db() as conn:
        cursor = conn.execute(
            "DELETE FROM events WHERE event_date < ?", (cutoff,)
        )
        deleted = cursor.rowcount
        if deleted:
            logger.info(f"purge_expired: {deleted} 条早于 {cutoff} 的事件已清理")
        return deleted

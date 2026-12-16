"""
12306 火车票实时查询（Day4 增强）。

功能：
  - 调用 12306 公开余票查询 API（/otn/leftTicket/query）
  - 解析 pipe-delimited 响应数据
  - 与日历事件做冲突检测（复用 conflict.py 的 ±窗口思路）
  - 按天分组，每天取 top 3 空闲车次
  - 按每天空闲数量降序排列
  - 无 Cookie / API 不可用时优雅降级

边界（重要）：
  - 只查询、只展示，不代订、不抓取个人信息。

═══════════ RAIL_COOKIE 获取方式 ═══════════

方法（推荐）：从浏览器复制已登录的 12306 Cookie

  1. 在 Chrome/Edge 打开 https://kyfw.12306.cn/otn/leftTicket/init
     并登录你的 12306 账号
  2. 按 F12 打开开发者工具 → Application（应用程序）标签
  3. 左侧 Storage → Cookies → https://kyfw.12306.cn
  4. 找到以下关键 Cookie，拼接为字符串：
       JSESSIONID=xxx; BIGipServerotn=xxx; RAIL_EXPIRATION=xxx; RAIL_DEVICEID=xxx
      （也可以直接复制整个 Cookie 请求头：在 Network 标签找一个请求，
       右键 → Copy → Copy request headers，粘贴出 Cookie: 后面的整段）
  5. 设置环境变量：
       Windows: set RAIL_COOKIE=你的Cookie字符串
       Linux/Mac: export RAIL_COOKIE=你的Cookie字符串
     或写入 calendar_backend/.env 文件：
       RAIL_COOKIE=你的Cookie字符串

方法（简单，无需登录）：自动获取公开页面 Cookie

  无需手动配置。程序会自动访问 12306 的公开页面获取基础会话 Cookie。
  注意：未登录状态下查询结果可能受限（部分车次不可见）。
  设置环境变量 RAIL_COOKIE_AUTO=1 启用自动获取。

══════════════════════════════════════════════
"""

import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from collections import defaultdict

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("train_query")

from agenda.travel import STATION_MAP, leftticket_url, _station_of

# ── 常量 ──────────────────────────────────────────────────────────────
_12306_QUERY_URL = "https://kyfw.12306.cn/otn/leftTicket/query"
_12306_INIT_URL = "https://kyfw.12306.cn/otn/leftTicket/init"
_12306_FALLBACK_URLS = [
    "https://kyfw.12306.cn/otn/leftTicket/queryZ",
    "https://kyfw.12306.cn/otn/leftTicket/queryA",
]
_DEFAULT_DAYS = 7
_TRANSIT_BUFFER = 60  # 赶火车提前量（分钟）
_CACHE_SESSION = {"cookie": None, "expires_at": 0}  # 缓存自动获取的 session

# 12306 leftTicketQuery 原始 pipe 字段索引。不要把 parts[35]（seat_types）
# 当成余票：它是席别代码串，曾导致几乎所有车次都被误判为“商务座有票”。
# 25 是部分车次的特等座/商务座备用位置，26 是无座，29 是硬座。
_SEAT_INDEX = {
    "商务座": (32, 25),
    "一等座": (31,),
    "二等座": (30,),
    "高级软卧": (21,),
    "软卧/动卧": (23,),
    "硬卧": (28,),
    "软座": (24,),
    "硬座": (29,),
    "无座": (26,),
}
_SEAT_LABELS = list(_SEAT_INDEX)
_SEAT_UNAVAILABLE = {"", "无", "--", "候补"}


# ── 车站码查找（城市/具体站名/电报码统一解析） ────────────────────────
def _resolve_train_input(name: str) -> Dict[str, Any]:
    """返回统一解析结果；城市沿用主要站默认值，具体站不被城市覆盖。"""
    from crud import get_station_by_code, resolve_station_query

    raw = str(name or "").strip()
    # 前端下拉框优先传电报码；代码是消除“南京/南京站”名称歧义的稳定标识。
    if len(raw) == 3 and raw.isascii() and raw.isalpha():
        from crud import _STATION_CODE_ALIASES
        code = _STATION_CODE_ALIASES.get(raw.upper(), raw.upper())
        row = get_station_by_code(code)
        if row and row.get("station_type") != "train":
            row = None
        if row:
            row = dict(row)
            from crud import _station_city
            row["city"] = _station_city(row)
            return {"status": "station", "query": raw, "selected": row, "candidates": [row]}
        mapped_name, mapped_code = STATION_MAP.get(code, ("", ""))
        if mapped_code:
            return {
                "status": "station", "query": raw,
                "selected": {"station_name": mapped_name, "station_code": mapped_code, "city": ""},
                "candidates": [],
            }

    result = resolve_station_query(name, station_type="train")
    if result.get("status") == "city":
        # 保留 STATION_MAP 中主要城市的默认枢纽站（如上海→虹桥）。
        mapped = STATION_MAP.get(name)
        if not mapped:
            try:
                from crud import get_stations_by_city_name
                rows = get_stations_by_city_name(name, station_type="train")
                city = rows[0].get("city") if rows else name
                mapped = STATION_MAP.get(city)
            except Exception:
                mapped = None
        if mapped and mapped[1]:
            selected = dict(result.get("selected") or {})
            selected.update({"station_name": mapped[0], "station_code": mapped[1]})
            result["selected"] = selected
        return result

    # 兼容内置表中可能存在、但 DB 尚未刷新的车站。
    if result.get("status") == "not_found" and name in STATION_MAP:
        sname, code = STATION_MAP[name]
        return {
            "status": "station", "query": name,
            "selected": {"station_name": sname, "station_code": code, "city": name},
            "candidates": [],
        }
    return result


def _find_station_code(name: str) -> Tuple[str, str]:
    """兼容旧调用：返回 (标准站名, 电报码)。歧义/未知返回空码。"""
    if not name:
        return ("", "")
    result = _resolve_train_input(name)
    selected = result.get("selected") or {}
    code = selected.get("station_code") or ""
    if code:
        return (selected.get("station_name") or name, code)
    return (f"{name}（请补充具体车站）", "")


def _station_error(result: Dict[str, Any], role: str) -> str:
    query = result.get("query") or ""
    if result.get("status") == "ambiguous":
        names = []
        for row in (result.get("candidates") or [])[:12]:
            names.append(f"{row.get('city')}{row.get('station_name')}({row.get('station_code')})")
        return f"{role}地「{query}」对应多个车站，请补充城市或具体站名：" + "、".join(names)
    return f"未识别{role}地车站「{query}」，请使用城市名、完整站名或12306电报码"


# ── 站码 -> 站名 缓存（主线程预热，工作线程只读）──────────────────────────
_STATION_NAME_CACHE: Dict[str, str] = {}


def _warm_station_name_cache() -> None:
    if _STATION_NAME_CACHE:
        return
    try:
        from crud import get_stations
        for row in get_stations(station_type="train"):
            code = str(row.get("station_code") or "").upper()
            if code:
                _STATION_NAME_CACHE.setdefault(code, row.get("station_name") or "")
    except Exception:
        pass
    for _n, (_nm, _c) in STATION_MAP.items():
        if _c:
            _STATION_NAME_CACHE.setdefault(str(_c).upper(), _nm)


def _station_name(code: str) -> str:
    c = str(code or "").upper()
    if not c:
        return ""
    return _STATION_NAME_CACHE.get(c, "")


# ── 12306 API 请求 ────────────────────────────────────────────────────
def _parse_train_from_pipe(raw: str) -> Optional[Dict[str, Any]]:
    """
    解析单条 pipe 分隔的列车数据。
    返回 {train_no, depart_time, arrive_time, duration, seats: {...}} 或 None。
    """
    try:
        parts = raw.split("|")
        if len(parts) < 40:
            return None
        train_no = parts[3] or ""
        depart_time = parts[8] or ""
        arrive_time = parts[9] or ""
        duration = parts[10] or ""

        if not train_no or not depart_time:
            return None

        seats = {}
        for label, indices in _SEAT_INDEX.items():
            raw = ""
            for idx in indices:
                if idx >= len(parts):
                    continue
                candidate = parts[idx] or ""
                if candidate:
                    raw = candidate
                    break
            # 空字符串与 “--” 都可能表示此车无该席别；统一为“无此席别”，
            # 与明确返回“无”的售罄区分。余票判断均不会把它当作可订。
            seats[label] = _normalize_seat(raw) if raw else "无此席别"

        return {
            "train_no": train_no,
            "train_no_raw": parts[2] or "",
            # parts[6]/[7] 是 12306 的到发电报码（站名需后续查库还原），
            # parts[16]/[17] 是该车次内的站序号，用于查票价，二者不能混用。
            "from_code": parts[6] if len(parts) > 6 else "",
            "to_code": parts[7] if len(parts) > 7 else "",
            "from_no": parts[16] if len(parts) > 16 else "",
            "to_no": parts[17] if len(parts) > 17 else "",
            "seat_types": parts[35] if len(parts) > 35 else "",
            "depart_time": depart_time,
            "arrive_time": arrive_time,
            "duration": duration,
            "seats": seats,
            "prices": {},
        }
    except Exception:
        return None


def _normalize_seat(val: str) -> str:
    """
    将 12306 原始余票值转为人性化显示。

    12306 返回格式：
      - "有" → 有票（数量未知）
      - 纯数字如 "34" → 剩余 34 张
      - "无" → 售罄
      - "--" / "" → 此车次无此席别
      - "候补" → 候补
      - 字母数字混合如 "9MOO" → 有余票（编码格式，显示"有"）
    """
    if not val or val == "--":
        return "无此席别"
    if val == "无":
        return "售罄"
    if val == "候补":
        return "候补"
    if val == "有":
        return "有"
    if val.isdigit():
        return f"{val}张"
    # 字母数字混合编码（如 9MOO / 3411），说明有余票但具体数量需解码
    # 保守显示为"有"
    return "有"


def _has_available_seat(train: Dict[str, Any]) -> bool:
    """任一实际席别有明确余票；无此席别、售罄和候补均不算可订。"""
    seats = train.get("seats") or {}
    return any(
        bool(val) and val not in _SEAT_UNAVAILABLE
        and val not in ("售罄", "无此席别")
        for val in seats.values()
    )


def _count_available(train: Dict[str, Any]) -> int:
    """统计有明确余票的席别数量（兼容 G/D 与 Z/T/K 普速）。"""
    seats = train.get("seats") or {}
    return sum(
        1 for val in seats.values()
        if val and val not in _SEAT_UNAVAILABLE
        and val not in ("售罄", "无此席别")
    )


import threading

_SESSION_LOCK = threading.Lock()

def _init_session() -> Optional[str]:
    """
    自动从 12306 公开页面获取基础会话 Cookie（带重试与线程锁）。

    访问 leftTicket/init 页面，从响应的 Set-Cookie 头提取 JSESSIONID
    和 BIGipServerotn。这是公开可访问的，无需登录。

    返回：Cookie 字符串，或 None（获取失败）。
    """
    global _CACHE_SESSION

    # 检查缓存（Cookie 有效期通常 30 分钟，保守缓存 10 分钟）
    if _CACHE_SESSION["cookie"] and time.time() < _CACHE_SESSION["expires_at"]:
        return _CACHE_SESSION["cookie"]

    with _SESSION_LOCK:
        # 双重检查：拿到锁后再看一次缓存，避免重复请求
        if _CACHE_SESSION["cookie"] and time.time() < _CACHE_SESSION["expires_at"]:
            return _CACHE_SESSION["cookie"]

        last_error = None
        for attempt in range(3):
            try:
                import urllib.request
                import ssl
                from http.cookiejar import CookieJar

                ctx = ssl.create_default_context()
                cj = CookieJar()
                opener = urllib.request.build_opener(
                    urllib.request.HTTPSHandler(context=ctx),
                    urllib.request.HTTPCookieProcessor(cj),
                )

                req = urllib.request.Request(_12306_INIT_URL, headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                    ),
                })
                with opener.open(req, timeout=10) as resp:
                    resp.read()

                cookies = []
                for c in cj:
                    cookies.append(f"{c.name}={c.value}")
                cookie_str = "; ".join(cookies) if cookies else None

                if cookie_str:
                    _CACHE_SESSION["cookie"] = cookie_str
                    _CACHE_SESSION["expires_at"] = time.time() + 600
                    logger.info(f"自动获取 12306 会话 Cookie 成功 ({len(cookies)} 项)"
                                f"{' (retry #'+str(attempt+1)+')' if attempt > 0 else ''}")
                return cookie_str
            except Exception as e:
                last_error = e
                if attempt < 2:
                    time.sleep(1 + attempt)
                    logger.info(f"12306 Cookie 获取重试 {attempt + 2}/3 ...")

        logger.warning(f"自动获取 12306 会话 Cookie 失败 (重试3次): {last_error}")
        return None


def _get_cookie() -> Optional[str]:
    """
    始终从 12306 公开页面自动获取基础会话 Cookie。
    设置 RAIL_COOKIE 环境变量可覆盖为已登录 Cookie（获取更完整数据，可选）。
    """
    # 手动覆盖（可选，已登录 Cookie 数据更完整）
    manual = os.environ.get("RAIL_COOKIE", "").strip()
    if manual:
        return manual

    # 默认自动获取公开会话
    return _init_session()


def warmup_rail_cookie():
    """服务启动时预热 12306 Cookie（后台线程，不阻塞启动）。"""
    def _warm():
        cookie = _init_session()
        if cookie:
            logger.info("12306 Cookie 预热成功，车次查询就绪")
        else:
            logger.warning("12306 Cookie 预热失败，首次查询可能降级")
    t = threading.Thread(target=_warm, daemon=True)
    t.start()
    return t

# ── 票价查询（12306 queryTicketPrice）────────────────────────────────
_PRICE_TTL = 600                 # 票价缓存 10 分钟
_PRICE_MAX_PER_DAY = 40          # 每天最多查多少趟车的票价，避免请求过多
_PRICE_SEAT_CODES = {            # 界面席别 → 12306 价格字段
    "二等座": "O",
    "一等座": "M",
    "商务座": "A9",
    "无座": "WZ",
}
_PRICE_CACHE: Dict[tuple, tuple] = {}


def _clean_price(v) -> str:
    s = str(v or "").replace("¥", "").replace("￥", "").strip()
    try:
        f = float(s)
    except Exception:
        return ""
    return str(int(f)) if f == int(f) else f"{f:.2f}"


def _fetch_price_one(train: Dict[str, Any], date_str: str, cookie: str, headers: Dict[str, str]) -> Dict[str, str]:
    key = (
        train.get("train_no_raw"), train.get("from_no"),
        train.get("to_no"), date_str, train.get("seat_types"),
    )
    hit = _PRICE_CACHE.get(key)
    if hit and time.time() - hit[0] < _PRICE_TTL:
        return hit[1]

    import urllib.parse
    import urllib.request
    import ssl

    params = {
        "train_no": train.get("train_no_raw") or "",
        "from_station_no": train.get("from_no") or "",
        "to_station_no": train.get("to_no") or "",
        "seat_types": train.get("seat_types") or "",
        "train_date": date_str,
    }
    url = "https://kyfw.12306.cn/otn/leftTicket/queryTicketPrice?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
        data = json.loads(resp.read().decode("utf-8-sig", "ignore"))

    d = data.get("data") or {}
    prices: Dict[str, str] = {}
    for label, code in _PRICE_SEAT_CODES.items():
        p = _clean_price(d.get(code))
        if p:
            prices[label] = p
    _PRICE_CACHE[key] = (time.time(), prices)
    return prices


def _attach_prices(trains: List[Dict[str, Any]], date_str: str,
                   cookie: str, headers: Dict[str, str]) -> None:
    """并发为前 N 趟车补充票价；失败不影响余票结果。"""
    targets = [t for t in trains[:_PRICE_MAX_PER_DAY] if t.get("train_no_raw")]
    if not targets:
        return
    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {pool.submit(_fetch_price_one, t, date_str, cookie, headers): t for t in targets}
            for fut in as_completed(futures, timeout=20):
                train = futures[fut]
                try:
                    train["prices"] = fut.result() or {}
                except Exception:
                    train["prices"] = {}
    except Exception as e:
        logger.warning(f"票价查询未全部完成: {e}")


# ── 12306 余票查询 ────────────────────────────────────────────────────
def _fetch_day(from_code: str, to_code: str, date_str: str):
    """
    查询某一天的余票数据。
    返回 (trains, reason)：
      trains 非 None（reason="ok"）→ 实时查询成功
      trains is None → 触发降级，reason 说明原因：
        "no_trains" : 请求成功但该线路无车次（最常见，非网络问题）
        "network"   : 12306 接口全部请求异常（网络/被限流）
        "cookie"    : 未获取到会话 Cookie
    """
    cookie = _get_cookie()
    if not cookie:
        logger.info(f"未获取到 12306 会话 Cookie，跳过 API 查询 ({date_str})。")
        return None, "cookie"

    params = {
        "leftTicketDTO.train_date": date_str,
        "leftTicketDTO.from_station": from_code,
        "leftTicketDTO.to_station": to_code,
        "purpose_codes": "ADULT",
    }
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Cookie": cookie,
        "Referer": "https://kyfw.12306.cn/otn/leftTicket/init",
    }

    urls = [_12306_QUERY_URL] + _12306_FALLBACK_URLS
    confirmed_empty = False
    for url in urls:
        try:
            import urllib.request
            import ssl

            query = "&".join(f"{k}={v}" for k, v in params.items())
            full_url = f"{url}?{query}"

            ctx = ssl.create_default_context()
            req = urllib.request.Request(full_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
                body = resp.read().decode("utf-8-sig", "ignore")
                data = json.loads(body)

            if not isinstance(data, dict) or data.get("status") is not True:
                logger.warning(f"12306 业务失败 ({url}): {data.get('messages') or data.get('msg') or 'status=false'}")
                continue  # 换备用 URL，不能当成“无车次”
            payload = data.get("data")
            if not isinstance(payload, dict) or not isinstance(payload.get("result"), list):
                logger.warning(f"12306 响应结构异常 ({url}): 缺少 data.result 列表")
                continue

            raw_results = payload["result"]
            if not raw_results:
                confirmed_empty = True
                continue
            trains = []
            for raw in raw_results:
                t = _parse_train_from_pipe(raw)
                if t:
                    trains.append(t)
            if not trains:
                logger.warning(f"12306 {len(raw_results)} 条原始记录均无法解析 ({url})")
                continue

            # 按发车时间排序后，为靠前的车次补充票价
            trains.sort(key=lambda t: t.get("depart_time") or "")
            _attach_prices(trains, date_str, cookie, headers)

            logger.info(f"12306 查询 {date_str}: {len(trains)} 趟车次 (method=live)")
            return trains, "ok"
        except Exception as e:
            logger.warning(f"12306 查询失败 ({url}): {e}")
            continue

    # 只有明确的 status=true + result=[] 才能确认无车；业务失败/限流/结构异常
    # 即使返回 HTTP 200，也必须归入查询失败，避免误导用户“没有车次”。
    return None, ("no_trains" if confirmed_empty else "network")


# ── 日历冲突检测 ─────────────────────────────────────────────────────
def _check_calendar_conflict(
    train_date: str,
    depart_time: str,
    arrive_time: str,
    events: List[Dict[str, Any]],
    buffer_minutes: int = _TRANSIT_BUFFER,
) -> Tuple[bool, List[str]]:
    """
    检测火车时间是否与当天日历事件冲突。

    冲突定义：事件时间落在 [depart - buffer, arrive + buffer] 范围内。
    返回 (has_conflict, conflicting_titles)。
    """
    if not events:
        return False, []

    try:
        dep_h, dep_m = map(int, depart_time.split(":"))
        dep_total = dep_h * 60 + dep_m
        arr_h, arr_m = map(int, arrive_time.split(":"))
        arr_total = arr_h * 60 + arr_m
    except (ValueError, AttributeError):
        return False, []

    conflicts = []
    for ev in events:
        if ev.get("event_date") != train_date:
            continue
        try:
            eh, em = map(int, ev["event_time"].split(":"))
            ev_total = eh * 60 + em
        except (ValueError, KeyError, AttributeError):
            continue

        # 事件时间是否在火车时间窗口内
        if (dep_total - buffer_minutes) <= ev_total <= (arr_total + buffer_minutes):
            conflicts.append(ev.get("title", "未知"))

    return len(conflicts) > 0, conflicts


# ── 降级数据生成 ─────────────────────────────────────────────────────
def _fallback_trains(from_station: str, to_station: str,
                     from_code: str, to_code: str,
                     date_str: str) -> List[Dict[str, Any]]:
    """
    无 API 时生成降级的占位车次（标记 method="fallback"）。
    不编造具体车次号，而是返回"请在 12306 查询"的提示。
    """
    return [
        {
            "train_no": "请在12306查询",
            "depart_time": "06:00",
            "arrive_time": "12:00",
            "duration": "约6h",
            "seats": {"二等座": "?", "一等座": "?", "商务座": "?"},
            "_fallback": True,
        },
        {
            "train_no": "请在12306查询",
            "depart_time": "10:00",
            "arrive_time": "16:00",
            "duration": "约6h",
            "seats": {"二等座": "?", "一等座": "?", "商务座": "?"},
            "_fallback": True,
        },
        {
            "train_no": "请在12306查询",
            "depart_time": "14:00",
            "arrive_time": "20:00",
            "duration": "约6h",
            "seats": {"二等座": "?", "一等座": "?", "商务座": "?"},
            "_fallback": True,
        },
    ]


# ── 主查询入口 ────────────────────────────────────────────────────────
def _arrival_day_offset(depart_time: str, arrive_time: str, duration: str = "") -> int:
    """返回相对出发日的到达天数；优先使用 12306 历时，避免只看钟点猜测。"""
    def minutes(value: str) -> Optional[int]:
        m = re.match(r"^(\d{1,3}):(\d{2})$", str(value or "").strip())
        if not m:
            return None
        hour, minute = int(m.group(1)), int(m.group(2))
        if minute > 59:
            return None
        return hour * 60 + minute

    dep = minutes(depart_time)
    arr = minutes(arrive_time)
    if dep is None or arr is None:
        return 0
    elapsed = minutes(duration)
    if elapsed is None or elapsed <= 0:
        elapsed = (arr - dep) % (24 * 60)
    # 23:31 + 21:10 => 次日 20:41；耗时可能超过 24 小时。
    return max(0, (dep + elapsed) // (24 * 60))


def _train_matches_filters(t: Dict[str, Any], train_type: str = "",
                           departure_time: str = "") -> bool:
    """按车型与出发时段过滤；无法识别的过滤值不擅自排除车次。"""
    number = str(t.get("train_no") or "").upper()
    kind = (train_type or "").strip()
    if kind:
        if "高铁" in kind or "高速" in kind:
            if not number.startswith(("G", "C")):
                return False
        elif "动车" in kind:
            if not number.startswith("D"):
                return False
        elif (
            any(k in kind for k in (
                "普速", "普通列车", "普快", "快速", "卧铺", "直达",
                "特快", "绿皮", "慢车",
            ))
            or re.search(r"(?<![A-Z0-9])[KTZ](?:\d+)?(?![A-Z])", kind, re.I)
        ):
            # “火车/列车/车次”是泛称，不代表普速；只有明确普速语义才排除 G/C/D。
            if number.startswith(("G", "C", "D")):
                return False

    period = (departure_time or "").strip()
    if period:
        m = re.match(r"^(\d{1,2}):(\d{2})", str(t.get("depart_time") or ""))
        if not m:
            return False
        hour = int(m.group(1))
        ranges = {
            "凌晨": (0, 5), "夜间": (0, 6), "早上": (5, 9),
            "上午": (8, 12), "中午": (11, 14), "下午": (12, 18),
            "傍晚": (17, 19), "晚上": (18, 24),
        }
        if period in ranges:
            start, end = ranges[period]
            if not (start <= hour < end):
                return False
    return True


def query_trains(
    from_station: str,
    to_station: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    events: Optional[List[Dict[str, Any]]] = None,
    train_type: str = "",
    departure_time: str = "",
) -> Dict[str, Any]:
    """
    查询火车票：按天返回 top 3 空闲车次，按空闲数量排序。

    参数：
        from_station : 出发城市/站名（如 "北京" 或 "北京南"）
        to_station   : 目的城市/站名
        start_date   : 开始日期，默认今天
        end_date     : 结束日期，默认今天+6
        events       : 日历事件列表（用于冲突检测），None 则从数据库取

    返回：
        {
          "from_station": str, "from_code": str,
          "to_station": str, "to_code": str,
          "date_range": {"start_date": str, "end_date": str},
          "days": [{date, available_count, trains: [...]}],
          "method": "live" | "fallback"
        }
    """
    from_resolution = _resolve_train_input(from_station)
    to_resolution = _resolve_train_input(to_station)
    from_selected = from_resolution.get("selected") or {}
    to_selected = to_resolution.get("selected") or {}
    # 关键：用户输入城市名（如“北京”）时，status=city，selected 默认套了一个
    # 枢纽站（北京南 VNP）。12306 对大城市按城市聚合——用任一属站码查询都会
    # 返回该市全部车站的车次，所以查询码保留默认枢纽即可；但展示名必须用城市名，
    # 否则会把“武汉→北京”错误显示/跳转到“武汉→北京南”。
    from_is_city = from_resolution.get("status") == "city"
    to_is_city = to_resolution.get("status") == "city"
    from_city_name = (from_selected.get("city") if from_is_city else None) or None
    to_city_name = (to_selected.get("city") if to_is_city else None) or None
    from_name = from_city_name or from_selected.get("station_name") or f"{from_station}（请补充具体车站）"
    from_code = from_selected.get("station_code") or ""
    to_name = to_city_name or to_selected.get("station_name") or f"{to_station}（请补充具体车站）"
    to_code = to_selected.get("station_code") or ""

    # 预热站码->站名缓存（供 per-train 站名还原 + 跳转链接选码）。
    _warm_station_name_cache()

    # 跳转链接选“站名正好等于城市名”的站码（如 北京→BJP），让 12306 页面的到达框
    # 显示城市名而不是默认枢纽名；数据查询仍用默认枢纽码（12306 按城市聚合，覆盖全市）。
    def _link_code(city_name: Optional[str], default_code: str) -> str:
        if not city_name:
            return default_code
        for code, name in _STATION_NAME_CACHE.items():
            if name == city_name:
                return code
        return default_code
    from_link_code = _link_code(from_city_name, from_code)
    to_link_code = _link_code(to_city_name, to_code)

    if not from_code or not to_code:
        hint = ""
        if not from_code:
            hint = _station_error(from_resolution, "出发")
        elif not to_code:
            hint = _station_error(to_resolution, "到达")
        return {
            "from_station": from_name, "from_code": from_code,
            "to_station": to_name, "to_code": to_code,
            "from_is_city": from_is_city, "to_is_city": to_is_city,
            "from_city": from_city_name or "", "to_city": to_city_name or "",
            "date_range": {"start_date": start_date, "end_date": end_date},
            "days": [],
            "method": "invalid_station",
            "hint": hint,
            "resolution": {
                "from": from_resolution,
                "to": to_resolution,
            },
        }

    # 默认日期范围
    today = datetime.now().date()
    start = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else today
    end = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else today + timedelta(days=_DEFAULT_DAYS - 1)

    # 获取日历事件（用于冲突检测）
    if events is None:
        try:
            from crud import get_events_by_range
            events = get_events_by_range(start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
        except Exception:
            events = []

    # 按天分组事件
    events_by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ev in events:
        events_by_day[ev.get("event_date", "")].append(ev)

    # 生成要查的日期列表
    date_list = []
    cur = start
    while cur <= end:
        date_list.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)

    # ── 并发查询（ThreadPoolExecutor）──
    from concurrent.futures import ThreadPoolExecutor, as_completed

    day_reasons: List[str] = []  # 收集每天的降级原因（list.append 受 GIL 保护，线程安全）

    # 预处理一天的完整结果
    def _process_day(ds: str) -> Dict[str, Any]:
        trains, reason = _fetch_day(from_code, to_code, ds)
        is_live = trains is not None
        if trains is None:
            day_reasons.append(reason)
            # 降级时不再塞假占位车次：线路无车就显示"当日无车次"，避免误导
            trains = []

        day_events = events_by_day.get(ds, [])
        for t in trains:
            t["from_station"] = _station_name(t.get("from_code"))
            t["to_station"] = _station_name(t.get("to_code"))
            t["arrive_day_offset"] = _arrival_day_offset(
                t.get("depart_time"), t.get("arrive_time"), t.get("duration"),
            )
            has_conflict, conflict_titles = _check_calendar_conflict(
                ds, t["depart_time"], t["arrive_time"], day_events
            )
            is_fb = t.pop("_fallback", False)
            t["has_conflict"] = has_conflict
            t["conflict_titles"] = conflict_titles
            t["available"] = (not is_fb) and _has_available_seat(t) and (not has_conflict)

        # 具体站查询不能把 12306 按城市聚合出的同城其他站车次挂到用户所选站名下。
        # 城市级查询仍保留各站结果，并由 from_station/to_station 明确实际乘降站。
        from_mismatched = 0
        to_mismatched = 0
        if not from_is_city:
            kept = []
            for t in trains:
                actual = str(t.get("from_code") or "").upper()
                if actual and actual != from_code:
                    from_mismatched += 1
                else:
                    kept.append(t)
            trains = kept
        if not to_is_city:
            kept = []
            for t in trains:
                actual = str(t.get("to_code") or "").upper()
                if actual and actual != to_code:
                    to_mismatched += 1
                else:
                    kept.append(t)
            trains = kept

        trains.sort(key=lambda t: (not t["available"], t["depart_time"]))
        if train_type or departure_time:
            trains = [t for t in trains if _train_matches_filters(t, train_type, departure_time)]
        available_trains = [t for t in trains if t["available"]]
        top3 = available_trains[:3]
        for t in top3:
            actual_from_name = t.get("from_station") or from_name
            actual_to_name = t.get("to_station") or to_name
            t["deeplink"] = leftticket_url(
                actual_from_name, t.get("from_code") or from_link_code,
                actual_to_name, t.get("to_code") or to_link_code, ds,
            )

        return {
            "date": ds,
            "available_count": len(available_trains),
            "total_count": len(trains),
            "trains": top3,
            "from_station_filtered_count": from_mismatched,
            "to_station_filtered_count": to_mismatched,
            "_live": is_live,
            "query_error": None if is_live else reason,
        }

    # 并发执行（max_workers=4 避免 12306 封 IP）
    days_result = []
    live_count = 0
    max_workers = min(4, len(date_list))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_process_day, ds): ds for ds in date_list}
        for future in as_completed(futures):
            try:
                day = future.result(timeout=15)
                if day.pop("_live", False):
                    live_count += 1
                days_result.append(day)
            except Exception as e:
                ds = futures[future]
                logger.warning(f"日期 {ds} 查询超时/失败: {e}，降级")
                days_result.append({
                    "date": ds,
                    "available_count": 0,
                    "total_count": 0,
                    "trains": [],
                    "query_error": "exception",
                })

    # 始终按出发日期先后排序：多天查询时也不能按“车次多少”把后面的日期顶到
    # days[0]，否则 agent 会播报/打开错误日期（如查明天却打开 12-16）。
    days_result.sort(key=lambda d: date_list.index(d["date"]) if d["date"] in date_list else 99)

    # 给每趟车补上实际到发站站名：12306 返回的是电报码，城市级查询时各车次
    # 终到站可能是该市任一属站（如“北京西/北京南/北京丰台”），必须还原成站名
    # 让用户看清楚每趟车到底到哪个站，而不是笼统显示查询用的默认枢纽。
    _warm_station_name_cache()
    for _d in days_result:
        for _t in _d.get("trains", []) or []:
            _t["from_station"] = _station_name(_t.get("from_code"))
            _t["to_station"] = _station_name(_t.get("to_code"))

    method = "live" if live_count > 0 else "fallback"
    failed_days = [
        {"date": d.get("date"), "reason": d.get("query_error")}
        for d in days_result if d.get("query_error") not in (None, "no_trains")
    ]
    no_train_days = [d.get("date") for d in days_result if d.get("query_error") == "no_trains"]
    if failed_days and live_count:
        status = "partial_failure"
    elif failed_days:
        status = "query_failed"
    else:
        status = "ok"
    hint = ""
    if status == "query_failed":
        hint = "12306 查询失败，未能确认是否有车次；请检查网络或稍后重试，不要说‘没有车次’"
    elif status == "partial_failure":
        hint = "部分日期查询失败；只能播报成功日期的结果，并明确说明失败日期尚未确认"
    elif no_train_days:
        hint = "成功响应的日期中未查询到直达车次，可尝试在 12306 中转换乘查询"
    return {
        "from_station": from_name, "from_code": from_code,
        "to_station": to_name, "to_code": to_code,
        # 城市级输入标记：消费方据此知道这是“全市”查询，每趟车的 to_station 才是实际终到站
        "from_is_city": from_is_city, "to_is_city": to_is_city,
        "from_city": from_city_name or "", "to_city": to_city_name or "",
        "date_range": {"start_date": start.strftime("%Y-%m-%d"), "end_date": end.strftime("%Y-%m-%d")},
        "days": days_result,
        "method": method,
        "status": status,
        "failed_days": failed_days,
        "no_train_days": no_train_days,
        "hint": hint,
    }

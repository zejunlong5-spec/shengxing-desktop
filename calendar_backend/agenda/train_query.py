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

# 席别索引映射（G/D 高铁动车常用）
_SEAT_INDEX = {
    "商务座": 35,   # 或特等座
    "一等座": 34,
    "二等座": 33,
    "无座": 29,
}
_SEAT_LABELS = ["商务座", "一等座", "二等座"]


# ── 车站码查找（支持模糊匹配） ────────────────────────────────────────
def _find_station_code(name: str) -> Tuple[str, str]:
    """
    根据城市名或站名查找电报码。
    先精确匹配 STATION_MAP 的 key → 站名，
    再模糊匹配（包含关系），
    最后回退到数据库查找（覆盖 STATION_MAP 之外的车站）。
    """
    if not name:
        return ("", "")
    # 精确匹配
    if name in STATION_MAP:
        return STATION_MAP[name]
    # 模糊匹配站名
    for city, (sname, scode) in STATION_MAP.items():
        if name in sname or sname in name or name in city or city in name:
            return (sname, scode)
    # 数据库回退（_station_of 有完整的 内置 → DB 链路）
    db_result = _station_of(name)
    if db_result[1]:
        return db_result
    # 未知
    return (f"{name}（请在 12306 选择车站）", "")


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
        for label, idx in _SEAT_INDEX.items():
            if idx < len(parts):
                raw = parts[idx] or ""
                seats[label] = _normalize_seat(raw) if raw else "售罄"

        return {
            "train_no": train_no,
            "train_no_raw": parts[2] or "",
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
        return "售罄"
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
    """判断车次是否有余票（任一座位类型非无/非空/非候补）。"""
    for label in _SEAT_LABELS:
        val = train.get("seats", {}).get(label, "")
        if val and val not in ("无", "--", "", "候补"):
            return True
    return False


def _count_available(train: Dict[str, Any]) -> int:
    """统计有余票的席别数量。"""
    cnt = 0
    for label in _SEAT_LABELS:
        val = train.get("seats", {}).get(label, "")
        if val and val not in ("无", "--", "", "候补"):
            cnt += 1
    return cnt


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
        data = json.loads(resp.read().decode("utf-8", "ignore"))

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
    got_response = False
    for url in urls:
        try:
            import urllib.request
            import ssl

            query = "&".join(f"{k}={v}" for k, v in params.items())
            full_url = f"{url}?{query}"

            ctx = ssl.create_default_context()
            req = urllib.request.Request(full_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)

            got_response = True
            if not data.get("status") or not data.get("data", {}).get("result"):
                continue  # 换备用 URL

            trains = []
            for raw in data["data"]["result"]:
                t = _parse_train_from_pipe(raw)
                if t:
                    trains.append(t)

            # 按发车时间排序后，为靠前的车次补充票价
            trains.sort(key=lambda t: t.get("depart_time") or "")
            _attach_prices(trains, date_str, cookie, headers)

            logger.info(f"12306 查询 {date_str}: {len(trains)} 趟车次 (method=live)")
            return trains, "ok"
        except Exception as e:
            logger.warning(f"12306 查询失败 ({url}): {e}")
            continue

    # 全部 URL 都试过：有响应但无 result → 线路无车；全部异常 → 网络问题
    return None, ("no_trains" if got_response else "network")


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
    from_name, from_code = _find_station_code(from_station)
    to_name, to_code = _find_station_code(to_station)

    if not from_code or not to_code:
        return {
            "from_station": from_name, "from_code": from_code,
            "to_station": to_name, "to_code": to_code,
            "date_range": {"start_date": start_date, "end_date": end_date},
            "days": [],
            "method": "fallback",
            "hint": "未识别到车站电报码，请在 12306 手动查询",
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
            has_conflict, conflict_titles = _check_calendar_conflict(
                ds, t["depart_time"], t["arrive_time"], day_events
            )
            is_fb = t.pop("_fallback", False)
            t["has_conflict"] = has_conflict
            t["conflict_titles"] = conflict_titles
            t["available"] = (not is_fb) and _has_available_seat(t) and (not has_conflict)

        trains.sort(key=lambda t: (not t["available"], t["depart_time"]))
        if train_type or departure_time:
            trains = [t for t in trains if _train_matches_filters(t, train_type, departure_time)]
        available_trains = [t for t in trains if t["available"]]
        top3 = available_trains[:3]
        for t in top3:
            t["deeplink"] = leftticket_url(from_name, from_code, to_name, to_code, ds)

        return {
            "date": ds,
            "available_count": len(available_trains),
            "total_count": len(trains),
            "trains": top3,
            "_live": is_live,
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
                })

    # 按日期恢复排序 + 空闲数量降序
    days_result.sort(key=lambda d: date_list.index(d["date"]) if d["date"] in date_list else 99)
    days_result.sort(key=lambda d: d["available_count"], reverse=True)

    method = "live" if live_count > 0 else "fallback"
    hint = ""
    if method == "fallback":
        if "cookie" in day_reasons or "network" in day_reasons:
            hint = "12306 连接失败，请检查网络连接或稍后重试"
        elif "no_trains" in day_reasons:
            hint = "该线路暂无直达车次，可尝试在 12306 中转换乘查询"
        else:
            hint = "12306 查询失败，当前为占位数据"
    return {
        "from_station": from_name, "from_code": from_code,
        "to_station": to_name, "to_code": to_code,
        "date_range": {"start_date": start.strftime("%Y-%m-%d"), "end_date": end.strftime("%Y-%m-%d")},
        "days": days_result,
        "method": method,
        "hint": hint,
    }

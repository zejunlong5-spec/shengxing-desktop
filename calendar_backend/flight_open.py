# -*- coding: utf-8 -*-
"""开放数据航班兜底：adsbdb（航线 / 呼号映射）+ adsb.lol（ADS-B 实时位置）。

为什么需要这个模块
------------------
声行原来的「实时航班动态」只有一条腿：飞常准 Aviation MCP（需 VARIFLIGHT_API_KEY）。
2026-12-29 实测该账号返回 HTTP 403「Insufficient balance / 余额不足」，
整条功能静默不可用——用户问「MU5102 现在到哪了」只能拿到一句报错，属于典型「功能当摆设」。

本模块补一条**免 key、真实、实时**的兜底链路（2026-12-29 实测活性）：

1. adsbdb  https://api.adsbdb.com/v0/callsign/{航班号}
   - 直接接受 IATA 航班号（如 MF8106），返回 ICAO 呼号（CXA8106）、航司、起降机场
     （含 IATA/ICAO 三字码、机场名、城市、经纬度）。
   - 未知呼号返回 404。
2. adsb.lol https://api.adsb.lol/v2/callsign/{ICAO 呼号}
   - 社区 ADS-B 实时状态：经纬度、气压高度(ft)、地速(kt)、航向、是否在地面、机型、注册号。
   - 查不到（已落地 / 未起飞 / 无覆盖）返回 200 且 ac 为空数组。

诚实边界（务必如实转述给用户）
------------------------------
- 开放数据只给「航线 + 飞机现在在哪」，**没有**延误、登机口、值机柜台、准点率。
  这些仍然需要飞常准额度；额度恢复后主链路自动优先，兜底自动让位。
- ADS-B 覆盖依赖地面接收机，地面滑行阶段常常没有信号；「查不到」不等于「航班取消了」。
- 「还要飞多久」是按当前地速与到目的地的球面距离估算，标注为估算值，不是航班计划到达时间。

所有字段都来自接口真实返回，缺失就留空，绝不编造。
"""

from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime
from typing import Any, Dict, Optional

try:
    import requests
except Exception:  # pragma: no cover - requests 是后端既有依赖
    requests = None  # type: ignore

try:
    from loguru import logger
except ImportError:  # pragma: no cover
    import logging
    logger = logging.getLogger("flight_open")

# ── 接口常量 ────────────────────────────────────────────────────────────────
ROUTE_URL = "https://api.adsbdb.com/v0/callsign/{cs}"
STATE_URL = "https://api.adsb.lol/v2/callsign/{cs}"
_TIMEOUT = 8.0            # 单次请求超时（秒）；两个接口实测 0.5~4.5s
_ROUTE_TTL = 6 * 3600.0   # 航线（呼号→起降机场）几乎不变，缓存 6 小时
_STATE_TTL = 45.0         # 实时位置缓存 45 秒：既省请求，又不至于播报过期位置
_UA = {"User-Agent": "shengxing-flight-open/1.0 (+local desktop assistant)"}

_CACHE: Dict[str, tuple] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 200

_FLIGHT_NO_RE = re.compile(r"^([A-Z0-9]{2,3})\s*[-_]?\s*(\d{1,4}[A-Z]?)$")


# ── 工具函数 ────────────────────────────────────────────────────────────────
def normalize_flight_no(flight_no: str) -> str:
    """把「mu 5102」「MU-5102」「mu5102」统一成「MU5102」；无法识别时返回空串。

    航司前缀必须含字母：纯数字（「5102」）不是航班号，不能当查询条件放过去。
    """
    raw = (flight_no or "").strip().upper().replace(" ", "")
    if not raw:
        return ""
    raw = raw.replace("-", "").replace("_", "")
    m = _FLIGHT_NO_RE.match(raw)
    if not m:
        return ""
    prefix = m.group(1)
    if not any(ch.isalpha() for ch in prefix):
        return ""
    return f"{prefix}{m.group(2)}"


# ── 中文播报用的静态映射（真实存在的航司，缺失就回退英文名，绝不编造） ────────
_AIRLINE_CN: Dict[str, str] = {
    "CES": "东方航空", "MU": "东方航空", "CCA": "中国国航", "CA": "中国国航",
    "CSN": "南方航空", "CZ": "南方航空", "CHH": "海南航空", "HU": "海南航空",
    "CSC": "四川航空", "3U": "四川航空", "CXA": "厦门航空", "MF": "厦门航空",
    "SHF": "上海航空", "FM": "上海航空", "CDG": "山东航空", "SC": "山东航空",
    "GCR": "天津航空", "GS": "天津航空", "CQH": "春秋航空", "9C": "春秋航空",
    "CNA": "中国联航", "KN": "中国联航", "DKH": "吉祥航空", "HO": "吉祥航空",
    "CSZ": "深圳航空", "ZH": "深圳航空", "LKE": "祥鹏航空", "8L": "祥鹏航空",
    "CHB": "西部航空", "PN": "西部航空", "UEA": "成都航空", "EU": "成都航空",
    "HXA": "华夏航空", "G5": "华夏航空", "YZR": "金鹏航空", "Y8": "金鹏航空",
    "JYH": "九元航空", "AQ": "九元航空", "RLH": "瑞丽航空", "DR": "瑞丽航空",
    "CBG": "北部湾航空", "GX": "北部湾航空", "CXN": "长安航空", "8C": "长安航空",
    "QDA": "青岛航空", "QW": "青岛航空", "CUH": "乌鲁木齐航空", "UQ": "乌鲁木齐航空",
    "TBA": "西藏航空", "TV": "西藏航空", "CGH": "多彩贵州航空", "GY": "多彩贵州航空",
    "OKA": "奥凯航空", "BK": "奥凯航空", "EPA": "东海航空", "DZ": "东海航空",
    "JYA": "金鹏航空", "9H": "金鹏航空", "MWM": "马印航空", "3W": "马印航空",
    "CYZ": "中原龙浩", "CF": "中原龙浩", "CSS": "顺丰航空", "O3": "顺丰航空",
}


def _airline_cn(route: Dict[str, Any]) -> str:
    """航司中文名：优先静态映射，其次接口英文名，都没有就留空。"""
    for key in (route.get("airline_icao") or "", route.get("airline_iata") or ""):
        if key and key.upper() in _AIRLINE_CN:
            return _AIRLINE_CN[key.upper()]
    return route.get("airline_name") or ""


def _localize_airport(ap: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """用声行自己的站点表把 IATA 三字码翻成中文机场名/城市（拿不到就保留英文）。"""
    if not ap:
        return ap
    code = (ap.get("iata") or "").strip().upper()
    if not code:
        return ap
    try:
        from crud import get_station_by_code
        row = get_station_by_code(code)
    except Exception:  # noqa: BLE001 - 站点表不可用不影响主流程
        return ap
    if not row:
        return ap
    name_cn = (row.get("station_name") or "").strip()
    city_cn = (row.get("city") or "").strip()
    if name_cn:
        ap["name_cn"] = name_cn
    if city_cn:
        ap["city_cn"] = city_cn
    return ap


# IATA 二字码 → ICAO 三字码（只放真实存在的航司；用户给的是 IATA 航班号，
# 而 ADS-B 广播的是 ICAO 呼号，adsbdb 查不到航线时靠这张表兜底查实时位置）
_IATA_TO_ICAO: Dict[str, str] = {
    "MU": "CES", "CA": "CCA", "CZ": "CSN", "HU": "CHH", "3U": "CSC",
    "MF": "CXA", "FM": "SHF", "SC": "CDG", "GS": "GCR", "9C": "CQH",
    "KN": "CNA", "HO": "DKH", "ZH": "CSZ", "8L": "LKE", "PN": "CHB",
    "EU": "UEA", "G5": "HXA", "Y8": "YZR", "AQ": "JYH", "DR": "RLH",
    "GX": "CBG", "8C": "CXN", "QW": "QDA", "UQ": "CUH", "TV": "TBA",
    "GY": "CGH", "BK": "OKA", "DZ": "EPA", "9H": "JYA", "3W": "MWM",
    "CF": "CYZ", "O3": "CSS",
}


def candidate_callsigns(flight_no: str) -> list:
    """IATA 航班号 → 可能的 ICAO 呼号候选（去重、保序）。

    注意「3U8888」这类以数字开头的二字码：正则的前缀是贪婪的，
    所以这里按 2 位和 3 位各切一次，只有命中航司表的前缀才做转换。
    """
    fno = normalize_flight_no(flight_no)
    if not fno:
        return []
    out = []
    for plen in (2, 3):
        if len(fno) <= plen:
            continue
        prefix, num = fno[:plen], fno[plen:]
        icao = _IATA_TO_ICAO.get(prefix)
        if not icao:
            continue
        out.append(f"{icao}{num}")
        if num.isdigit():
            # 少数航司呼号会补零（CES05102 / CES005102），一并试
            out.append(f"{icao}{num.zfill(4)}")
            out.append(f"{icao}{num.zfill(5)}")
    out.append(fno)
    seen = set()
    uniq = []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def _cache_get(key: str):
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if not entry:
            return None
        ts, data = entry
        if time.time() - ts > data.get("_ttl", 0):
            _CACHE.pop(key, None)
            return None
        return data


def _cache_set(key: str, data: Dict[str, Any], ttl: float) -> None:
    payload = dict(data)
    payload["_ttl"] = ttl
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), payload)
        if len(_CACHE) > _CACHE_MAX:
            for k in sorted(_CACHE, key=lambda x: _CACHE[x][0])[: _CACHE_MAX // 2]:
                _CACHE.pop(k, None)


def clear_cache() -> None:
    """测试/手动刷新用。"""
    with _CACHE_LOCK:
        _CACHE.clear()


def _get_json(url: str, timeout: float = _TIMEOUT):
    """返回 (data, error)。error 为 None 表示成功；data 为 None 表示没数据。

    5xx / 网络抖动只重试一次（间隔 0.4s）：实测 adsbdb 偶发 502，
    不重试就会把「暂时抖了一下」播报成「查不到这趟航班」。
    404 是明确的「没有这条记录」，绝不重试。
    """
    if requests is None:
        return None, "缺少 requests 依赖"
    last_err = None
    for attempt in range(2):
        try:
            resp = requests.get(url, timeout=timeout, headers=_UA)
        except Exception as e:  # 网络类异常一律归一成可播报的话
            last_err = f"网络不通：{e}"
            if attempt == 0:
                time.sleep(0.4)
                continue
            return None, last_err
        if resp.status_code == 404:
            return None, "not_found"
        if resp.status_code >= 500:
            last_err = f"接口返回 HTTP {resp.status_code}"
            if attempt == 0:
                time.sleep(0.4)
                continue
            return None, last_err
        if resp.status_code != 200:
            return None, f"接口返回 HTTP {resp.status_code}"
        try:
            return resp.json(), None
        except Exception as e:
            return None, f"接口返回不是 JSON：{e}"
    return None, last_err or "未知错误"


def _airport(rec: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(rec, dict):
        return None
    out = {
        "iata": rec.get("iata_code") or "",
        "icao": rec.get("icao_code") or "",
        "name": rec.get("name") or "",
        "city": rec.get("municipality") or "",
        "country": rec.get("country_name") or "",
        "latitude": rec.get("latitude"),
        "longitude": rec.get("longitude"),
    }
    if not (out["iata"] or out["icao"] or out["name"]):
        return None
    return out


def _haversine_km(lat1, lon1, lat2, lon2) -> Optional[float]:
    try:
        lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    except (TypeError, ValueError):
        return None
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _heading_text(track) -> str:
    """航向角 → 中文方位词（八方位）。"""
    try:
        t = float(track) % 360.0
    except (TypeError, ValueError):
        return ""
    names = ["正北", "东北", "正东", "东南", "正南", "西南", "正西", "西北"]
    return names[int((t + 22.5) // 45) % 8]


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return f


# ── 单步查询 ────────────────────────────────────────────────────────────────
def resolve_route(flight_no: str) -> Dict[str, Any]:
    """航班号 → 航线信息。返回 {"ok": bool, "route": {...}|None, "error": str}。"""
    fno = normalize_flight_no(flight_no)
    if not fno:
        return {"ok": False, "route": None, "error": "航班号格式不对，应该是航司二字码加数字，比如 MU5102"}

    key = f"route|{fno}"
    cached = _cache_get(key)
    if cached is not None:
        return {"ok": cached.get("route") is not None, "route": cached.get("route"),
                "error": cached.get("error"), "cached": True}

    data, err = _get_json(ROUTE_URL.format(cs=fno))
    route = None
    error = None
    if err == "not_found":
        error = f"没查到航班 {fno} 的航线信息（可能航班号写错，或这趟航班不在开放数据里）"
    elif err:
        error = f"航线查询失败：{err}"
    else:
        fr = ((data or {}).get("response") or {}).get("flightroute") or {}
        airline = fr.get("airline") or {}
        route = {
            "flight_no": fno,
            "callsign_icao": (fr.get("callsign_icao") or "").strip().upper(),
            "callsign_iata": (fr.get("callsign_iata") or "").strip().upper(),
            "airline_name": airline.get("name") or "",
            "airline_icao": airline.get("icao") or "",
            "airline_iata": airline.get("iata") or "",
            "origin": _airport(fr.get("origin")),
            "destination": _airport(fr.get("destination")),
        }
        if not route["callsign_icao"]:
            route = None
            error = f"航线接口没返回 {fno} 的呼号，无法继续查实时位置"
        else:
            route["airline_name_cn"] = _airline_cn(route)
            route["origin"] = _localize_airport(route.get("origin"))
            route["destination"] = _localize_airport(route.get("destination"))

    _cache_set(key, {"route": route, "error": error}, _ROUTE_TTL)
    return {"ok": route is not None, "route": route, "error": error}


def live_state(callsign: str) -> Dict[str, Any]:
    """ICAO 呼号 → 实时位置。返回 {"ok": bool, "state": {...}|None, "error": str}。"""
    cs = (callsign or "").strip().upper()
    if not cs:
        return {"ok": False, "state": None, "error": "没有呼号"}

    key = f"state|{cs}"
    cached = _cache_get(key)
    if cached is not None:
        return {"ok": cached.get("state") is not None, "state": cached.get("state"),
                "error": cached.get("error"), "cached": True}

    data, err = _get_json(STATE_URL.format(cs=cs))
    state = None
    error = None
    if err:
        error = f"实时位置查询失败：{err}"
    else:
        ac = (data or {}).get("ac") or []
        if not ac:
            error = "现在没有查到这架飞机的实时位置（可能已落地、还没起飞，或不在 ADS-B 覆盖范围）"
        else:
            a = ac[0] if isinstance(ac[0], dict) else {}
            alt_baro = a.get("alt_baro")
            on_ground = isinstance(alt_baro, str) and alt_baro.strip().lower() == "ground"
            alt_ft = None if on_ground else _num(alt_baro)
            gs_kt = _num(a.get("gs"))
            state = {
                "callsign": (a.get("flight") or cs).strip().upper(),
                "hex": a.get("hex") or "",
                "registration": (a.get("r") or "").strip(),
                "aircraft_type": (a.get("t") or "").strip(),
                "latitude": _num(a.get("lat")),
                "longitude": _num(a.get("lon")),
                "altitude_ft": alt_ft,
                "altitude_m": None if alt_ft is None else round(alt_ft * 0.3048),
                "ground_speed_kt": gs_kt,
                "ground_speed_kmh": None if gs_kt is None else round(gs_kt * 1.852),
                "track": _num(a.get("track")),
                "heading_text": _heading_text(a.get("track")),
                "on_ground": bool(on_ground),
                "baro_rate": _num(a.get("baro_rate")),
                "seen_s": _num(a.get("seen")),
                "squawk": a.get("squawk") or "",
                "emergency": a.get("emergency") or "",
            }
            if state["latitude"] is None or state["longitude"] is None:
                state = None
                error = "接口返回的实时位置缺经纬度"

    _cache_set(key, {"state": state, "error": error}, _STATE_TTL)
    return {"ok": state is not None, "state": state, "error": error}


# ── 聚合：一次给出「航线 + 实时位置 + 可播报的话」 ─────────────────────────
def query_open_status(flight_no: str) -> Dict[str, Any]:
    """免 key 兜底查询。返回结构与 routes.flights 的 variflight 结果尽量兼容：

    {
      "source": "open_adsb",
      "flight_no": ..., "date": 今天,
      "detail": {...},              # 兼容字段：航司/起降/机型/状态
      "realtime_location": {...}|None,
      "punctuality": None,          # 开放数据没有准点率
      "route": {...}|None, "state": {...}|None,
      "spoken": "……",               # 可直接播报的一句话
      "limitations": "……",          # 必须如实转述的边界
      "page_url": 飞常准该航班页,
      "fetched_at": ...
    }
    """
    fno = normalize_flight_no(flight_no)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not fno:
        return {
            "source": "open_adsb", "ok": False, "flight_no": (flight_no or "").strip().upper(),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "error": "航班号格式不对，应该是航司二字码加数字，比如 MU5102",
            "spoken": "航班号格式不对，应该是航司二字码加数字，比如 MU5102。",
            "limitations": _LIMITATIONS, "fetched_at": now,
        }

    route_res = resolve_route(fno)
    route = route_res.get("route")
    # adsbdb 只覆盖有计划航线的航班；查不到时用 IATA→ICAO 呼号再试一次。
    # 只试第一个（不带补零的）呼号：实测同一个航班在 adsbdb 里 IATA/ICAO 是同一条记录，
    # 为补零变体再打接口只会增加被限流的概率。
    if not route:
        for cand in candidate_callsigns(fno):
            if cand == fno:
                continue
            alt = resolve_route(cand)
            if alt.get("route"):
                route = alt["route"]
                route_res = alt
            break

    state = None
    state_error = None
    cands = []
    if route and route.get("callsign_icao"):
        cands.append(route["callsign_icao"])
    cands.extend(candidate_callsigns(fno)[:3])
    tried = set()
    for cand in cands:
        if not cand or cand in tried:
            continue
        tried.add(cand)
        st = live_state(cand)
        if st.get("state"):
            state = st["state"]
            state_error = None
            break
        state_error = st.get("error")

    origin = (route or {}).get("origin") or {}
    dest = (route or {}).get("destination") or {}

    detail = {
        "flight_no": fno,
        "airline": (route or {}).get("airline_name_cn") or (route or {}).get("airline_name") or "",
        "dep": origin.get("iata") or "",
        "arr": dest.get("iata") or "",
        "dep_name": origin.get("name_cn") or origin.get("name") or "",
        "arr_name": dest.get("name_cn") or dest.get("name") or "",
        "dep_city": origin.get("city_cn") or origin.get("city") or "",
        "arr_city": dest.get("city_cn") or dest.get("city") or "",
        "aircraft_type": (state or {}).get("aircraft_type") or "",
        "aircraft_number": (state or {}).get("registration") or "",
        # 开放数据没有航班状态字段，只能给「空中 / 地面」这类由位置推出来的事实
        "status": ("空中" if state and not state.get("on_ground")
                   else "地面" if state and state.get("on_ground") else ""),
        "scheduled_dep": "", "actual_dep": "", "scheduled_arr": "", "actual_arr": "",
        "dep_terminal": "", "arr_terminal": "", "checkin_counter": "", "gate": "",
    }

    realtime = None
    if state:
        realtime = {
            "latitude": state.get("latitude"),
            "longitude": state.get("longitude"),
            "altitude": state.get("altitude_m"),
            "altitude_ft": state.get("altitude_ft"),
            "heading": state.get("track"),
            "heading_text": state.get("heading_text"),
            "ground_speed": state.get("ground_speed_kmh"),
            "ground_speed_kt": state.get("ground_speed_kt"),
            "on_ground": state.get("on_ground"),
            "timestamp": now,
        }

    # 距离目的地 / 预计剩余时间（估算，必须说成估算）
    remaining_km = None
    eta_min = None
    if state and dest.get("latitude") is not None and dest.get("longitude") is not None:
        remaining_km = _haversine_km(state.get("latitude"), state.get("longitude"),
                                     dest.get("latitude"), dest.get("longitude"))
        if remaining_km is not None:
            remaining_km = round(remaining_km)
        kmh = state.get("ground_speed_kmh")
        if remaining_km and kmh and kmh > 50 and not state.get("on_ground"):
            eta_min = int(round(remaining_km / kmh * 60))

    spoken = _build_spoken(fno, route, state, remaining_km, eta_min, route_res, state_error)

    return {
        "source": "open_adsb",
        "ok": bool(route or state),
        "flight_no": fno,
        "date": datetime.now().strftime("%Y-%m-%d"),
        "detail": detail,
        "punctuality": None,
        "realtime_location": realtime,
        "route": route,
        "state": state,
        "remaining_km": remaining_km,
        "eta_minutes": eta_min,
        "spoken": spoken,
        "limitations": _LIMITATIONS,
        "error": None if (route or state) else (route_res.get("error") or state_error or "没查到这趟航班"),
        "page_url": f"https://www.variflight.com/flight/{fno}.html",
        "fetched_at": now,
    }


_LIMITATIONS = (
    "实时位置与航线来自开放 ADS-B 数据（adsbdb + adsb.lol），真实但覆盖有限；"
    "延误、登机口、值机柜台、准点率这些只有飞常准有，额度不足时查不到。"
)


_TRANSIENT_MARKERS = ("网络不通", "HTTP 5", "超时", "timeout", "Timeout", "Connection", "连接")


def _friendly_error(err: str) -> str:
    """把技术性失败（网络抖动 / 5xx）转成能直接播报的话；业务性失败原样保留。"""
    if not err:
        return ""
    if any(m in err for m in _TRANSIENT_MARKERS):
        return "航班数据服务暂时没响应，过一会儿再问我"
    return err


def _build_spoken(fno, route, state, remaining_km, eta_min, route_res, state_error) -> str:
    parts = []
    if route:
        origin = route.get("origin") or {}
        dest = route.get("destination") or {}
        seg = f"{fno}"
        airline_cn = route.get("airline_name_cn") or route.get("airline_name") or ""
        if airline_cn:
            seg += f"（{airline_cn}）"
        o = (origin.get("city_cn") or origin.get("name_cn") or origin.get("city")
             or origin.get("name") or origin.get("iata") or "")
        d = (dest.get("city_cn") or dest.get("name_cn") or dest.get("city")
             or dest.get("name") or dest.get("iata") or "")
        if o and d:
            seg += f"，{o}飞{d}"
        parts.append(seg)
    else:
        seg = f"{fno}"
        m = _FLIGHT_NO_RE.match(fno)
        if m and _AIRLINE_CN.get(m.group(1)):
            seg += f"（{_AIRLINE_CN[m.group(1)]}）"
        parts.append(seg)
        if state:
            parts.append("没查到这趟航班的起降机场，只能告诉你飞机现在在哪")

    if state:
        if state.get("on_ground"):
            parts.append("现在在地面上（停机坪或滑行）")
        else:
            bits = []
            if state.get("altitude_m"):
                bits.append(f"高度约 {state['altitude_m']} 米")
            if state.get("ground_speed_kmh"):
                bits.append(f"时速约 {state['ground_speed_kmh']} 公里")
            if state.get("heading_text"):
                bits.append(f"往{state['heading_text']}飞")
            parts.append("现在在空中，" + "，".join(bits) if bits else "现在在空中")
        if remaining_km:
            tail = f"离目的地还有约 {remaining_km} 公里"
            if eta_min:
                if eta_min >= 60:
                    tail += f"，按现在的速度估算还要 {eta_min // 60} 小时 {eta_min % 60} 分钟"
                else:
                    tail += f"，按现在的速度估算还要约 {eta_min} 分钟"
            parts.append(tail)
        if state.get("aircraft_type"):
            parts.append(f"机型 {state['aircraft_type']}")
    else:
        # 航线没查到时，播报航线的失败原因比播报位置的失败原因更有用
        route_err = (route_res or {}).get("error") if not route else None
        parts.append(_friendly_error(route_err or state_error or "") or "暂时没查到实时位置")

    # 只有真的拿到航线或位置时，才补一句「登机口/延误查不到」；
    # 连航班都没查到时这句话是噪音，不能播。
    if route or state:
        parts.append("登机口、延误和准点率需要飞常准额度，现在查不到")
    return "。".join(p.rstrip("。") for p in parts) + "。"


def available() -> bool:
    """兜底链路是否具备运行条件（只查依赖，不发网络请求）。"""
    return requests is not None

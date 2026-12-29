"""机票查询（数据源：飞猪 Fliggy 官方 AI 开放平台，免 Key、免浏览器）

历史数据源为聚合数据「航班订票查询」，因其免费次数耗尽且无干净的免费时刻表 API，
改用开源项目 FlyClaw 验证过的飞猪官方接口（见 fliggy_client.py），
国内约 1 秒返回航班号 / 起降时刻 / 机场 / 航站楼 / 参考价。价格以下单页为准，
列表里保留「去携程预订」入口跳转携程实时价。
"""

import threading
import time
from datetime import date as _date, timedelta
from typing import Optional

from fastapi import APIRouter, Query
from loguru import logger
from response import ok

import fliggy_client
import variflight_client
from config import FLIGHT_CACHE_TTL, FLIGHT_STATUS_CACHE_TTL

router = APIRouter(prefix="/api/flights", tags=["机票查询"])

# ── 查询结果缓存：同航线同日期内复用，减少飞猪接口调用 ──
# TTL 可在 .env 用 FLIGHT_CACHE_TTL（秒）调整，默认 12 小时
_FLIGHT_CACHE: dict = {}
_FLIGHT_CACHE_TTL = FLIGHT_CACHE_TTL

# ── 实时航班状态缓存：同航班同日期内复用，减少飞常准积分消耗 ──
# 状态会变动（延误/登机口更新），TTL 短（默认 10 分钟），可在 .env 用 FLIGHT_STATUS_CACHE_TTL 覆盖
_STATUS_CACHE: dict = {}
_STATUS_CACHE_TTL = FLIGHT_STATUS_CACHE_TTL
# 保护两个缓存的并发读写：get 的过期 pop、set 的容量清理遍历在并发下可能抛异常
_CACHE_LOCK = threading.Lock()


def _cache_key(from_code: str, to_code: str, date: str) -> str:
    return f"{from_code.upper()}|{to_code.upper()}|{date or ''}"


def _cache_get(key: str):
    with _CACHE_LOCK:
        entry = _FLIGHT_CACHE.get(key)
        if not entry:
            return None
        ts, data = entry
        if time.time() - ts > _FLIGHT_CACHE_TTL:
            _FLIGHT_CACHE.pop(key, None)
            return None
        return data


def _cache_set(key: str, data) -> None:
    with _CACHE_LOCK:
        _FLIGHT_CACHE[key] = (time.time(), data)
        if len(_FLIGHT_CACHE) > 500:
            for k in sorted(_FLIGHT_CACHE, key=lambda x: _FLIGHT_CACHE[x][0])[:250]:
                _FLIGHT_CACHE.pop(k, None)


@router.get("/config")
def flight_config():
    """前端用来判断机票数据源是否可用。

    时刻表（飞猪）免 Key 始终可用；实时状态优先飞常准（需 VARIFLIGHT_API_KEY），
    飞常准不可用（没配 key / 余额不足 / 上游无数据）时自动落到开放 ADS-B 兜底
    （status_fallback=open_adsb，免 key，但只有航线与实时位置，没有延误/登机口）。"""
    try:
        import flight_open
        fallback = "open_adsb" if flight_open.available() else ""
    except Exception:  # noqa: BLE001
        fallback = ""
    return ok({
        "configured": True,
        "source": "fliggy",
        "status_configured": variflight_client.is_configured(),
        "status_source": "variflight",
        "status_fallback": fallback,
    })


def _fmt_price(v) -> str:
    try:
        f = float(v)
        return str(int(f)) if f.is_integer() else f"{f:.2f}"
    except Exception:
        return ""


def _normalize(rec: dict) -> dict:
    """飞猪记录 → 前端兼容字段（与旧聚合数据输出形状保持一致，前端无需改动）。"""
    price = _fmt_price(rec.get("price"))
    return {
        "flightno": rec.get("flightno") or "",
        "airline": rec.get("airline") or "",
        "from_code": rec.get("from_code") or "",
        "to_code": rec.get("to_code") or "",
        "from_terminal": rec.get("from_terminal") or "",
        "to_terminal": rec.get("to_terminal") or "",
        "depart_time": rec.get("depart_time") or "",
        "arrive_time": rec.get("arrive_time") or "",
        "depart_date_add": rec.get("depart_date_add") or "0",
        "arrive_date_add": rec.get("arrive_date_add") or "0",
        "craft": rec.get("craft") or "",
        "stopnum": str(rec.get("stopnum") or 0),
        "costtime": rec.get("costtime") or "",
        "punctualrate": "",
        "minprice": price,
        "price": price,
        "discount": "",
        "cabinname": rec.get("cabin") or "",
        "airporttax": "",
        "fueltax": "",
    }


def _ctrip_url(from_code: str, to_code: str, dep_date: str) -> str:
    """携程当前有效深链（实测 2026-12-12）：/online/list/oneway-{机场码小写}-{机场码小写}
    注意：带尾缀 0 的 oneway-wuh0-tfu0 以及斜杠式 /oneway/wuh0-tfu0 都会被重定向到
    机票首页并显示无关的默认机场，必须用不带 0 的连字符格式。"""
    _fc = from_code.lower()
    _tc = to_code.lower()
    return (
        f"https://flights.ctrip.com/online/list/oneway-{_fc}-{_tc}"
        f"?depdate={dep_date}"
        f"&cabin=y_s_c_f&adult=1&child=0&infant=0"
    )


def _resolve_flight_endpoints(value: str, role: str):
    """Resolve a city to all of its airports, or a specific airport to one code."""
    raw = str(value or "").strip()
    if len(raw) == 3 and raw.isascii() and raw.isalpha():
        return [raw.upper()], None
    from crud import resolve_station_query
    result = resolve_station_query(raw, station_type="airport")
    if result.get("status") == "city":
        codes = []
        for row in result.get("candidates") or []:
            code = str(row.get("station_code") or "").upper()
            if len(code) == 3 and code.isascii() and code.isalpha() and code not in codes:
                codes.append(code)
        if codes:
            return codes, None
        return "", f"{role}城市「{raw}」没有可用于在线机票查询的 IATA 三字码"
    if result.get("selected"):
        selected = result["selected"]
        code = selected.get("station_code") or ""
        if len(code) == 3 and code.isascii() and code.isalpha():
            return [code.upper()], None
        name = selected.get("station_name") or raw
        return [], f"{role}机场「{name}」没有可用于在线机票查询的 IATA 三字码"
    if result.get("status") == "ambiguous":
        names = [
            f"{r.get('city')}{r.get('station_name')}({r.get('station_code')})"
            for r in result.get("candidates", [])[:12]
        ]
        return [], f"{role}机场「{raw}」有多个候选，请补充城市或国家：" + "、".join(names)
    return [], f"没找到{role}地「{raw}」的机场，请确认城市、机场名称或三字码"


def _resolve_flight_endpoint(value: str, role: str):
    """Backward-compatible single-code resolver for callers requiring one airport."""
    codes, error = _resolve_flight_endpoints(value, role)
    if error:
        return "", error
    if len(codes) > 1:
        names = "、".join(codes)
        return "", f"{role}城市有多个机场（{names}），请指定具体机场"
    return codes[0], None


def _search_single_route(from_code: str, to_code: str, dep_date: str):
    """Query one airport pair, using the same cache as the HTTP route."""
    ck = _cache_key(from_code, to_code, dep_date)
    cached = _cache_get(ck)
    if cached is not None:
        data = dict(cached)
        data["cached"] = True
        return data, None

    try:
        recs = fliggy_client.search_flights(from_code, to_code, dep_date)
    except Exception as e:
        logger.warning(f"飞猪机票查询失败 {from_code}->{to_code} {dep_date}: {e}")
        return None, str(e)

    flights = [_normalize(r) for r in (recs or [])]
    ctrip_url = _ctrip_url(from_code, to_code, dep_date)
    for flight in flights:
        flight["ctrip_url"] = ctrip_url

    result_data = {
        "configured": True,
        "source": "fliggy",
        "from": from_code.upper(),
        "to": to_code.upper(),
        "date": dep_date,
        "count": len(flights),
        "flights": flights,
        "ctrip_url": ctrip_url,
        "cached": False,
    }
    result_data["query_status"] = "ok"
    if not flights:
        result_data["hint"] = "未查询到该航线当日航班"
    _cache_set(ck, result_data)
    return result_data, None


def search_flights(*, from_code: str, to_code: str, date: Optional[str] = None):
    """Airport-code query used by both the route and the Agent tool."""
    dep_date = date or (_date.today() + timedelta(days=1)).isoformat()
    data, error = _search_single_route(from_code, to_code, dep_date)
    if data is not None:
        return ok(data)
    return ok({
        "configured": True,
        "flights": [],
        "from": from_code.upper(),
        "to": to_code.upper(),
        "date": dep_date,
        "count": 0,
        "query_status": "query_failed",
        "error": f"航班查询失败：{error}。可点击「去携程预订」直接查看实时价",
        "ctrip_url": _ctrip_url(from_code, to_code, dep_date),
    })


@router.get("/search")
def search_flights_route(
    from_code: str = Query(..., alias="from", description="出发城市、机场全名或三字码"),
    to_code: str = Query(..., alias="to", description="到达城市、机场全名或三字码"),
    date: Optional[str] = Query(None, description="出发日期 YYYY-MM-DD"),
):
    """按城市或具体机场查询；城市有多个机场时合并全部机场航线。"""
    from_codes, from_error = _resolve_flight_endpoints(from_code, "出发")
    to_codes, to_error = _resolve_flight_endpoints(to_code, "到达")
    if from_error or to_error:
        from response import fail
        fail(from_error or to_error, 400)

    dep_date = date or (_date.today() + timedelta(days=1)).isoformat()
    if len(from_codes) == 1 and len(to_codes) == 1:
        return search_flights(from_code=from_codes[0], to_code=to_codes[0], date=dep_date)

    # Sequential requests keep third-party rate usage predictable. Most cities
    # have one airport; only multi-airport cities incur a small number of calls.
    flights = []
    errors = []
    queried_routes = []
    cached_any = False
    ctrip_url = ""
    for origin in from_codes:
        for destination in to_codes:
            data, error = _search_single_route(origin, destination, dep_date)
            queried_routes.append(f"{origin}->{destination}")
            if error:
                errors.append(f"{origin}->{destination}: {error}")
                continue
            cached_any = cached_any or bool(data.get("cached"))
            ctrip_url = ctrip_url or data.get("ctrip_url") or ""
            flights.extend(data.get("flights") or [])

    deduped = {}
    for flight in flights:
        key = (
            str(flight.get("flightno") or "").upper(),
            flight.get("from_code"), flight.get("to_code"),
            flight.get("depart_time"), flight.get("arrive_time"),
        )
        deduped[key] = flight
    merged = list(deduped.values())
    merged.sort(key=lambda f: (str(f.get("depart_time") or ""), str(f.get("flightno") or "")))
    result_data = {
        "configured": True,
        "source": "fliggy",
        "from": ",".join(from_codes),
        "to": ",".join(to_codes),
        "from_airports": from_codes,
        "to_airports": to_codes,
        "queried_routes": queried_routes,
        "date": dep_date,
        "count": len(merged),
        "flights": merged,
        "ctrip_url": ctrip_url or _ctrip_url(from_codes[0], to_codes[0], dep_date),
        "cached": cached_any,
        "partial_errors": errors,
        "query_status": (
            "query_failed" if errors and len(errors) == len(queried_routes)
            else "partial_failure" if errors
            else "ok"
        ),
    }
    if not merged and errors and len(errors) == len(queried_routes):
        result_data["error"] = "相关机场航线均查询失败，未能确认是否有航班；可前往携程查看"
        result_data["hint"] = result_data["error"]
    elif errors:
        result_data["hint"] = "部分机场航线查询失败，以下仅覆盖成功返回的组合，不能视为全部机场结果"
    elif not merged:
        result_data["hint"] = "成功查询的机场组合均未返回当日航班"
    return ok(result_data)


# ════════════════════════════════════════════════════════════════════
# 实时航班状态（飞常准 Aviation MCP）：延误 / 实时位置 / 准点率
# ════════════════════════════════════════════════════════════════════
def _unwrap(v):
    """FastAPI 的 Query/Path 默认值在被直接（非 HTTP）调用时会原样传入，
    agent 同进程直调 route 函数时可能拿到 <Query> 对象，这里统一兜底成 None。"""
    return v if isinstance(v, str) else None


def _status_cache_key(flight_no: str, date: str, dep: str, arr: str) -> str:
    return f"{flight_no.upper()}|{date or ''}|{dep.upper()}|{arr.upper()}"


def _status_cache_get(key: str):
    with _CACHE_LOCK:
        entry = _STATUS_CACHE.get(key)
        if not entry:
            return None
        ts, data = entry
        if time.time() - ts > _STATUS_CACHE_TTL:
            _STATUS_CACHE.pop(key, None)
            return None
        return data


def _status_cache_set(key: str, data) -> None:
    with _CACHE_LOCK:
        _STATUS_CACHE[key] = (time.time(), data)
        if len(_STATUS_CACHE) > 500:
            for k in sorted(_STATUS_CACHE, key=lambda x: _STATUS_CACHE[x][0])[:250]:
                _STATUS_CACHE.pop(k, None)


def _open_fallback(flight_no: str, q_date: str, reason: str):
    """飞常准不可用（没配 key / 余额不足 / 上游无数据）时，用开放 ADS-B 数据兜底。

    2026-12-29 实测：飞常准账号返回 HTTP 403「余额不足」，实时航班动态整条不可用。
    兜底链路（adsbdb 航线 + adsb.lol 实时位置）免 key、真实、实时，
    能回答「这趟航班飞哪、现在在哪、还要多久」，但**没有**延误/登机口/准点率——
    这些必须在返回里如实标注，不能让调用方误以为拿到了完整航班动态。
    """
    try:
        import flight_open
    except Exception as e:  # noqa: BLE001
        logger.warning(f"开放航班数据模块不可用: {e}")
        return None
    if not flight_open.available():
        return None
    try:
        data = flight_open.query_open_status(flight_no)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"开放航班数据查询异常 {flight_no}: {e}")
        return None
    if not data or not data.get("ok"):
        return None
    data["configured"] = True
    data["fallback_from"] = "variflight"
    data["fallback_reason"] = reason
    data["cached"] = False
    data["date"] = data.get("date") or q_date
    logger.info(
        f"航班动态走开放数据兜底 {flight_no} {q_date}（原因：{reason[:60]}）"
    )
    return ok(data)


@router.get("/status")
def flight_status(
    flight_no: str = Query(..., alias="flightNo", description="航班号，含航司二字码，如 MU5102"),
    date: Optional[str] = Query(None, description="航班日期 YYYY-MM-DD，默认今天"),
    dep: Optional[str] = Query(None, description="出发机场三字码，可选，帮助精确定位"),
    arr: Optional[str] = Query(None, description="到达机场三字码，可选，帮助精确定位"),
):
    """按航班号 + 日期查实时状态：计划/实际起降、是否延误、值机柜台/登机口、机型、
    飞机注册号、准点率，以及（飞机空中时）实时位置经纬度/高度。数据源飞常准，需配置 VARIFLIGHT_API_KEY。"""
    from datetime import datetime as _dt

    flight_no = (_unwrap(flight_no) or "").strip().upper()
    q_date = (_unwrap(date) or "").strip() or _dt.today().strftime("%Y-%m-%d")
    q_dep = (_unwrap(dep) or "").strip().upper()
    q_arr = (_unwrap(arr) or "").strip().upper()

    # 未配置 key → 先试开放数据兜底，实在没有再给友好提示（不报错）
    if not variflight_client.is_configured():
        fb = _open_fallback(flight_no, q_date, "未配置飞常准 VARIFLIGHT_API_KEY")
        if fb is not None:
            return fb
        return ok({
            "configured": False,
            "source": "variflight",
            "flight_no": flight_no,
            "date": q_date,
            "hint": (
                "未配置飞常准 VARIFLIGHT_API_KEY，开放数据兜底也没查到这趟航班。"
                "可前往 https://ai.variflight.com 注册（新用户送 50 元体验额度），"
                "在控制台创建密钥后写入后端 .env 的 VARIFLIGHT_API_KEY，重启即可。"
                "时刻表与参考价查询仍可用（飞猪免 key）。"
            ),
        })

    ck = _status_cache_key(flight_no, q_date, q_dep, q_arr)
    cached = _status_cache_get(ck)
    if cached is not None:
        cached["cached"] = True
        return ok(cached)

    try:
        data = variflight_client.query_flight_status(
            flight_no, q_date, dep=q_dep, arr=q_arr,
            include_punctuality=True, include_location=True,
        )
    except variflight_client.VariflightConfigError as e:
        fb = _open_fallback(flight_no, q_date, f"飞常准配置缺失：{e}")
        if fb is not None:
            return fb
        return ok({"configured": False, "source": "variflight", "flight_no": flight_no, "date": q_date, "hint": str(e)})
    except variflight_client.VariflightAuthError as e:
        logger.warning(f"飞常准鉴权失败 {flight_no} {q_date}: {e}")
        fb = _open_fallback(flight_no, q_date, f"飞常准鉴权失败（多为余额不足）：{e}")
        if fb is not None:
            return fb
        return ok({"configured": True, "source": "variflight", "flight_no": flight_no, "date": q_date,
                   "error": f"飞常准鉴权失败：{e}；开放数据兜底也没查到这趟航班"})
    except variflight_client.VariflightApiError as e:
        logger.info(f"飞常准航班状态无数据 {flight_no} {q_date}: {e}")
        fb = _open_fallback(flight_no, q_date, f"飞常准无该航班数据：{e}")
        if fb is not None:
            return fb
        return ok({"configured": True, "source": "variflight", "flight_no": flight_no, "date": q_date,
                   "error": f"未查询到该航班状态：{e}"})
    except Exception as e:
        logger.exception(f"飞常准航班状态查询异常 {flight_no} {q_date}")
        fb = _open_fallback(flight_no, q_date, f"飞常准查询异常：{e}")
        if fb is not None:
            return fb
        return ok({"configured": True, "source": "variflight", "flight_no": flight_no, "date": q_date,
                   "error": f"航班状态查询失败：{e}"})

    result_data = {
        "configured": True,
        "source": "variflight",
        "flight_no": data.get("flight_no", flight_no),
        "date": data.get("date", q_date),
        "detail": data.get("detail") or {},
        "punctuality": data.get("punctuality"),
        "realtime_location": data.get("realtime_location"),
        "raw": data.get("raw") or {},
        "credits_used": data.get("credits_used", 0),
        "cached": False,
        "fetched_at": _dt.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _status_cache_set(ck, result_data)
    return ok(result_data)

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
    时刻表（飞猪）免 Key 始终可用；实时状态（飞常准）需要配置 VARIFLIGHT_API_KEY。"""
    return ok({
        "configured": True,
        "source": "fliggy",
        "status_configured": variflight_client.is_configured(),
        "status_source": "variflight",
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
    """携程当前有效深链：/online/list/oneway-{机场码小写}0-{机场码小写}0
    旧 /oneway/城市码-城市码 已失效会重定向到首页（实测 2026-12）。"""
    _fc = from_code.lower()
    _tc = to_code.lower()
    return (
        f"https://flights.ctrip.com/online/list/oneway/"
        f"{_fc}0-{_tc}0?depdate={dep_date}"
        f"&cabin=y_s_c_f&adult=1&child=0&infant=0"
    )


@router.get("/search")
def search_flights(
    from_code: str = Query(..., alias="from", description="出发机场三字码或中文城市名"),
    to_code: str = Query(..., alias="to", description="到达机场三字码或中文城市名"),
    date: Optional[str] = Query(None, description="出发日期 YYYY-MM-DD"),
):
    """按出发/到达机场三字码（或中文城市名）+ 日期查询航班时刻表与参考价。"""
    dep_date = date or (_date.today() + timedelta(days=1)).isoformat()

    # 命中缓存 → 直接返回，不调用飞猪
    ck = _cache_key(from_code, to_code, dep_date)
    cached = _cache_get(ck)
    if cached is not None:
        cached["cached"] = True
        return ok(cached)

    try:
        recs = fliggy_client.search_flights(from_code, to_code, dep_date)
    except Exception as e:
        logger.warning(f"飞猪机票查询失败 {from_code}->{to_code} {dep_date}: {e}")
        return ok({
            "configured": True,
            "flights": [],
            "error": f"航班查询失败：{e}。可点击「去携程预订」直接查看实时价",
        })

    if not recs:
        return ok({
            "configured": True,
            "from": from_code.upper(),
            "to": to_code.upper(),
            "date": dep_date,
            "count": 0,
            "flights": [],
            "hint": "未查询到该航线当日航班",
            "ctrip_url": _ctrip_url(from_code, to_code, dep_date),
        })

    flights = [_normalize(r) for r in recs]
    ctrip_url = _ctrip_url(from_code, to_code, dep_date)
    for f in flights:
        f["ctrip_url"] = ctrip_url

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
    _cache_set(ck, result_data)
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

    # 未配置 key → 友好提示，不报错
    if not variflight_client.is_configured():
        return ok({
            "configured": False,
            "source": "variflight",
            "flight_no": flight_no,
            "date": q_date,
            "hint": (
                "未配置飞常准 VARIFLIGHT_API_KEY，无法查实时状态。"
                "请前往 https://ai.variflight.com 注册（新用户送 50 元体验额度），"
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
        return ok({"configured": False, "source": "variflight", "flight_no": flight_no, "date": q_date, "hint": str(e)})
    except variflight_client.VariflightAuthError as e:
        logger.warning(f"飞常准鉴权失败 {flight_no} {q_date}: {e}")
        return ok({"configured": True, "source": "variflight", "flight_no": flight_no, "date": q_date,
                   "error": f"飞常准鉴权失败：{e}"})
    except variflight_client.VariflightApiError as e:
        logger.info(f"飞常准航班状态无数据 {flight_no} {q_date}: {e}")
        return ok({"configured": True, "source": "variflight", "flight_no": flight_no, "date": q_date,
                   "error": f"未查询到该航班状态：{e}"})
    except Exception as e:
        logger.exception(f"飞常准航班状态查询异常 {flight_no} {q_date}")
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

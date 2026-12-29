"""agent/tools.py —— 把现有业务能力包装成 LLM 可调用的工具。

工具直接调用同进程的业务函数（crud / agenda / routes.flights），不走 HTTP，
避免重复的参数校验与序列化开销。

对外暴露：
    get_tools()        → OpenAI function-calling schema 列表（传给 LLM）
    execute_tool(name, args) → 执行结果字符串（喂回 LLM 作为 tool message）
    get_tool_names()   → 工具名列表
"""
import json
import inspect
import re
import urllib.parse
import urllib.request
from datetime import datetime, date as date_cls, timedelta
from typing import Dict, Any, List, Callable, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("agent.tools")


# ── 结果统一信封（喂回 LLM 的字符串）───────────────────────────────
def _ok(data: Any, msg: str = "", **extra: Any) -> str:
    payload = {"ok": True, "msg": msg, "data": data}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False, default=str)


def _err(msg: str) -> str:
    return json.dumps({"ok": False, "msg": msg}, ensure_ascii=False)


# WMO 天气代码 → 中文（Open-Meteo 用，数据真实）
_WMO_CN = {
    0: "晴", 1: "大部晴朗", 2: "局部多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "中阵雨", 82: "大阵雨",
    85: "阵雪", 86: "大阵雪",
    95: "雷暴", 96: "雷暴伴小冰雹", 99: "雷暴伴大冰雹",
}


# ════════════════════════════════════════════════════════════════════
# 工具实现
# ════════════════════════════════════════════════════════════════════

def _get_current_time(args: Dict) -> str:
    now = datetime.now()
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return _ok({
        "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "weekday": weekdays[now.weekday()],
        "timestamp": int(now.timestamp()),
    })


def _create_event(args: Dict) -> str:
    title = (args.get("title") or "").strip()
    event_date = (args.get("event_date") or "").strip()
    event_time = (args.get("event_time") or "").strip()
    if not title or not event_date or not event_time:
        return _err("创建日程需要 title、event_date(YYYY-MM-DD)、event_time(HH:MM)")
    description = args.get("description", "") or ""
    category = args.get("category", "default") or "default"
    reminder = bool(args.get("reminder", True))
    force = bool(args.get("force", False))

    # 冲突检查（与 routes/events 保持一致）
    if not force:
        try:
            from conflict import check_conflict, describe_conflicts
            conflicts = check_conflict(event_date, event_time)
            if conflicts:
                return _ok(
                    {"conflict": True, "conflicts": conflicts,
                     "message": describe_conflicts(conflicts)},
                    "该时段已有日程冲突，请向用户说明并确认是否强制创建（force=true）或换时间",
                )
        except Exception as e:
            logger.warning(f"冲突检查失败: {e}")

    try:
        from crud import add_event, get_event_by_id
        eid = add_event(title, event_date, event_time, description, category, reminder)
        return _ok(get_event_by_id(eid), "日程已创建")
    except Exception as e:
        logger.exception("create_event 失败")
        return _err(f"创建日程失败：{e}")


def _query_events(args: Dict) -> str:
    try:
        from crud import (get_events_by_date, get_events_by_month,
                          get_events_by_range, search_events, get_all_events)
        keyword = args.get("keyword")
        date = args.get("date")
        year = args.get("year")
        month = args.get("month")
        start_date = args.get("start_date")
        end_date = args.get("end_date")

        if keyword and date:
            rows = search_events(keyword, date)
        elif keyword:
            rows = search_events(keyword)
        elif start_date and end_date:
            rows = get_events_by_range(start_date, end_date)
        elif date:
            rows = get_events_by_date(date)
        elif year and month:
            rows = get_events_by_month(int(year), int(month))
        else:
            rows = get_all_events()

        slim = [{
            "id": r.get("id"),
            "title": r.get("title"),
            "event_date": r.get("event_date"),
            "event_time": r.get("event_time"),
            "category": r.get("category"),
            "description": r.get("description"),
            "reminder": r.get("reminder"),
        } for r in rows]
        return _ok(slim, f"共 {len(slim)} 条日程")
    except Exception as e:
        logger.exception("query_events 失败")
        return _err(f"查询日程失败：{e}")


def _update_event(args: Dict) -> str:
    event_id = args.get("event_id")
    if event_id is None:
        return _err("修改日程需要 event_id（先 query_events 拿到）")
    fields = {}
    for k in ("title", "event_date", "event_time", "description", "category", "reminder"):
        if args.get(k) is not None:
            fields[k] = args[k]
    if not fields:
        return _err("没有可更新的字段")
    force = bool(args.get("force", False))

    try:
        from crud import update_event, get_event_by_id
        from conflict import check_conflict, describe_conflicts
        # 修改前快照：随结果返回给前端，用于匹配 IndexedDB 里的旧记录
        before = get_event_by_id(event_id)
        # 改了日期/时间 → 重新冲突检查
        if ("event_date" in fields or "event_time" in fields) and not force:
            cur = before or {}
            nd = fields.get("event_date", cur.get("event_date"))
            nt = fields.get("event_time", cur.get("event_time"))
            conflicts = check_conflict(nd, nt, exclude_id=event_id)
            if conflicts:
                return _ok(
                    {"conflict": True, "conflicts": conflicts,
                     "message": describe_conflicts(conflicts)},
                    "该时段已有日程冲突，请向用户确认是否强制修改（force=true）或换时间",
                )
        if not update_event(event_id, **fields):
            return _err("更新失败，事件可能不存在")
        return _ok(get_event_by_id(event_id), "日程已更新", before=before)
    except Exception as e:
        logger.exception("update_event 失败")
        return _err(f"修改日程失败：{e}")


def _delete_event(args: Dict) -> str:
    event_id = args.get("event_id")
    if event_id is None:
        return _err("删除日程需要 event_id（先 query_events 拿到）")
    try:
        from crud import delete_event, get_event_by_id
        ev = get_event_by_id(event_id)
        if not delete_event(event_id):
            return _err("删除失败，事件可能不存在")
        return _ok(ev, "日程已删除")
    except Exception as e:
        logger.exception("delete_event 失败")
        return _err(f"删除日程失败：{e}")


def _query_trains(args: Dict) -> str:
    from_station = (args.get("from_station") or "").strip()
    to_station = (args.get("to_station") or "").strip()
    if not from_station or not to_station:
        return _err("查火车票需要 from_station 和 to_station（城市名或站名）")
    # 兼容 LLM 常传的 date（单日）： schema 里是 start_date/end_date，
    # 若直接忽略 date，会退化成“今天起 7 天”，导致播报/打开错误日期。
    # start_date 语义是“出发日期”，只有显式传 end_date 才查多天。
    date_only = args.get("date")
    start_date = args.get("start_date") or date_only
    end_date = args.get("end_date")
    if not start_date:
        return _err("查火车票还缺少出发日期 start_date；请询问用户具体哪一天，不要默认查今天起七天")
    if start_date and not end_date:
        end_date = start_date  # 明确单日：不要默认展开成 7 天
    # 日期校验：长会话里模型可能被历史旧时间带偏，把“明天”算成过去日期，
    # 导致查到 12306 对过去日期返回的空响应，被误报成“网络错误”。
    # 这里拦截过去/非法日期，并明确告知今天日期，强制模型用 get_current_time 重算。
    today = datetime.now().date()
    for _label, _val in (("出发日期", start_date), ("返程日期", end_date)):
        if not _val:
            continue
        try:
            _d = datetime.strptime(_val, "%Y-%m-%d").date()
        except ValueError:
            return _err(f"{_label}格式不正确：{_val}，请使用 YYYY-MM-DD")
        if _d < today:
            return _err(
                f"{_label}={_val} 是过去的日期（今天是 {today.strftime('%Y-%m-%d')}），"
                f"12306 不提供过去日期的余票查询。请先调用 get_current_time 确认当前日期，"
                f"再重新推算用户要查询的日期。"
            )
    try:
        from agenda.train_query import query_trains
        result = query_trains(
            from_station, to_station, start_date, end_date,
            train_type=args.get("train_type") or "",
            departure_time=args.get("departure_time") or "",
        )
        days = result.get("days", [])
        slim_days = []
        for day in days:
            trains = []
            for t in day.get("trains", [])[:8]:   # 每天最多 8 条，控 token
                trains.append({
                    "train_no": t.get("train_no"),
                    # 城市级查询时这里是该车次的实际到发站（如“武汉→北京西”），
                    # 而不是查询用的默认枢纽；播报时优先用这两个字段。
                    "from_station": t.get("from_station") or "",
                    "to_station": t.get("to_station") or "",
                    "depart_time": t.get("depart_time"),
                    "arrive_time": t.get("arrive_time"),
                    "duration": t.get("duration"),
                    "seats": t.get("seats"),
                    "available": t.get("available"),
                    "has_conflict": t.get("has_conflict"),
                    "deeplink": t.get("deeplink"),
                    "date": day.get("date"),
                })
            slim_days.append({"date": day.get("date"), "trains": trains})
        if result.get("method") == "invalid_station":
            return _err(result.get("hint") or "无法识别出发或到达车站，请补充城市或具体站名")
        query_status = result.get("status") or "ok"
        if query_status == "query_failed":
            return _err(result.get("hint") or "12306 查询失败，未能确认是否有车次；请稍后重试")
        returned = sum(len(d.get("trains") or []) for d in slim_days)
        total = sum(int(d.get("total_count") or 0) for d in days) or returned
        available = sum(int(d.get("available_count") or 0) for d in days)
        msg = (f"查询完成，数据来源：{result.get('method')}"
               f"（live=实时12306，fallback=无cookie降级）。"
               f"匹配车次共 {total} 趟，其中当前标记可订 {available} 趟；"
               f"以下仅为优先推荐的 {returned} 条，不是全部结果。"
               "每趟车的 from_station/to_station 是该车次真实的出发站/到达站，"
               "播报具体车次时必须使用这两个站名（例如“终到北京西”），"
               "不得用查询输入的城市名或默认枢纽站替代；只有不针对具体车次的总体描述"
               "才可用 from_display/to_display 的城市名。"
               "播报时必须说明这是优先推荐，并告诉用户还有更多车次可以继续查询，"
               "不得把推荐条数说成全部总数。仅查询，未预订。")
        if query_status == "partial_failure":
            failed = result.get("failed_days") or []
            msg += f"注意：{len(failed)} 个日期查询失败、尚未确认，不得说这些日期无车；请明确告知用户只确认了成功日期。"
        elif total == 0 and result.get("no_train_days"):
            msg += "成功响应的日期未查到直达车次，请如实说明，不要凭记忆编造任何车次号、时刻或票价。"
        return _ok({
            "method": result.get("method"),
            "query_status": query_status,
            "failed_days": result.get("failed_days") or [],
            "from": from_station,
            "to": to_station,
            # 解析后的展示名（城市级输入时是城市名，如“北京”，不是默认枢纽“北京南”）
            "from_display": result.get("from_station") or from_station,
            "to_display": result.get("to_station") or to_station,
            "from_is_city": bool(result.get("from_is_city")),
            "to_is_city": bool(result.get("to_is_city")),
            "total_count": total,
            "available_count": available,
            "returned_count": returned,
            "days": slim_days,
            # 明确告知模型：本工具只查票/给跳转链接，没有也不可能产生订单
            "booking_status": "not_booked",
            "notice": "仅查询结果与12306购票链接，未预订、未下单、未出票；用户选定后只能引导其本人打开链接登录付款。",
        }, msg)
    except Exception as e:
        logger.exception("query_trains 失败")
        return _err(f"查火车票失败：{e}")


# 航司二字码 → 官网首页。航班结果里附带，前端自动打开对应航司官网；
# 未命中的回退飞常准该航班动态页（可直接看实时状态，比盲开官网首页有用）。
_AIRLINE_OFFICIAL_URLS: Dict[str, str] = {
    "CA": "https://www.airchina.com.cn/",            # 中国国际航空
    "MU": "https://www.ceair.com/",                  # 中国东方航空
    "FM": "https://www.ceair.com/",                  # 上海航空（东航系）
    "CZ": "https://www.csair.com/cn/",               # 中国南方航空
    "HU": "https://www.hainanairlines.com/",         # 海南航空
    "MF": "https://www.xiamenair.com/",              # 厦门航空
    "ZH": "https://www.shenzhenairlines.com/",       # 深圳航空
    "3U": "https://www.sichuanair.com/",             # 四川航空
    "SC": "https://www.shandongair.com.cn/",         # 山东航空
    "9C": "https://www.ch.com/",                     # 春秋航空
    "HO": "https://www.juneyaoair.com/",             # 吉祥航空
    "KN": "https://www.flychinaunited.com/",         # 中国联合航空
    "EU": "https://www.cdal.com.cn/",                # 成都航空
    "GJ": "https://www.loongair.cn/",                # 长龙航空
    "AQ": "https://www.9air.com/",                   # 九元航空
    "DZ": "https://www.donghaiair.com/",             # 东海航空
    "OQ": "https://www.chongqingairlines.com.cn/",   # 重庆航空
    "NS": "https://www.hbhk.com.cn/",                # 河北航空
    "QW": "https://www.qdairlines.com/",             # 青岛航空
    "BK": "https://www.okair.net/",                  # 奥凯航空
    "PN": "https://www.westair.cn/",                 # 西部航空
    "GS": "https://www.tianjin-air.com/",            # 天津航空
}


def _airline_page_url(flightno: str) -> str:
    """航班号（如 MU5102）→ 对应航司官网 URL；未命中回退飞常准该航班页。"""
    code = (flightno or "")[:2].upper()
    if code in _AIRLINE_OFFICIAL_URLS:
        return _AIRLINE_OFFICIAL_URLS[code]
    if flightno:
        return f"https://www.variflight.com/flight/{urllib.parse.quote(flightno.upper())}.html"
    return ""


def _query_flights(args: Dict) -> str:
    from_city = (args.get("from_city") or "").strip()
    to_city = (args.get("to_city") or "").strip()
    date = args.get("date")
    day_period = str(args.get("departure_time") or "").strip()
    if not from_city or not to_city:
        return _err("查机票需要 from_city 和 to_city")
    if not date:
        return _err("查机票还缺少出发日期 date；请询问用户具体哪一天，不要自行默认明天")
    # 城市名 → 机场三字码
    try:
        from routes.flights import _resolve_flight_endpoints
        from_codes, from_error = _resolve_flight_endpoints(from_city, "出发")
        to_codes, to_error = _resolve_flight_endpoints(to_city, "到达")
        if from_error or to_error:
            return _err(from_error or to_error)
    except Exception as e:
        logger.exception("机场查询失败")
        return _err(f"机场查询失败：{e}")
    # 日期校验：长会话里模型可能被历史旧时间带偏，把“明天”算成过去日期，
    # 导致飞猪对过去日期返回空响应（query_status=ok 但无航班），被误报成“查不到航班”。
    # 这里拦截过去/非法日期，明确告知今天日期，强制模型用 get_current_time 重算。
    if date:
        try:
            _d = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            return _err(f"出发日期格式不正确：{date}，请使用 YYYY-MM-DD")
        _today = datetime.now().date()
        if _d < _today:
            return _err(
                f"出发日期={date} 是过去的日期（今天是 {_today.strftime('%Y-%m-%d')}），"
                f"无法查询过去日期的机票。请先调用 get_current_time 确认当前日期，"
                f"再重新推算用户要查询的日期。"
            )
    try:
        from routes.flights import search_flights, search_flights_route
        if len(from_codes) == 1 and len(to_codes) == 1:
            from_code, to_code = from_codes[0], to_codes[0]
            resp = search_flights(from_code=from_code, to_code=to_code, date=date)
        else:
            # City-level queries (for example Shanghai) cover all airports;
            # a explicitly named airport still resolves to one code above.
            from_code, to_code = ",".join(from_codes), ",".join(to_codes)
            resp = search_flights_route(from_code=from_city, to_code=to_city, date=date)
        data = resp.get("data", {}) if isinstance(resp, dict) else {}
        query_status = data.get("query_status") or "ok"
        if query_status == "query_failed":
            return _err(data.get("error") or data.get("hint") or "航班查询失败，未能确认是否有航班；请稍后重试或前往携程查看")
        all_flights = data.get("flights", []) or []
        if day_period:
            def in_period(f):
                try:
                    hour = int(str(f.get("depart_time") or "99:99").split(":", 1)[0])
                except (TypeError, ValueError):
                    return False
                if day_period in ("早上", "早晨", "上午"):
                    return 5 <= hour < 12
                if day_period == "中午":
                    return 11 <= hour < 14
                if day_period == "下午":
                    return 12 <= hour < 18
                if day_period in ("晚上", "傍晚", "夜里"):
                    return 18 <= hour <= 23
                return True
            flights = [f for f in all_flights if in_period(f)]
        else:
            flights = all_flights
        ctrip_url = data.get("ctrip_url") or ""
        cached = bool(data.get("cached", False))
        slim = []
        for f in flights[:12]:
            slim.append({
                "flightno": f.get("flightno"),
                "airline": f.get("airline"),
                "from": f.get("from_code"),
                "to": f.get("to_code"),
                "depart_time": f.get("depart_time"),
                "arrive_time": f.get("arrive_time"),
                "costtime": f.get("costtime"),
                "stopnum": f.get("stopnum"),
                "price": f.get("price") or f.get("minprice"),
                "ctrip_url": f.get("ctrip_url") or ctrip_url,
                "airline_page_url": _airline_page_url(f.get("flightno")),
            })
        all_total = int(data.get("count") or len(all_flights) or 0)
        route_total = len(flights) if day_period else all_total
        msg = f"本次找到 {route_total} 个航班"
        if day_period:
            msg += f"（按{day_period}出发筛选；全天原始结果 {all_total} 个）"
        msg += f"，以下提供 {len(slim)} 条用于摘要"
        if route_total > len(slim):
            msg += "；播报时说明这是优先推荐，还有更多航班可继续查询，不得把推荐条数说成全部"
        if data.get("from_airports") or data.get("to_airports"):
            msg += "；已按用户城市合并所有机场，不要再次要求用户在这些机场中选择"
        if query_status == "partial_failure":
            errors = data.get("partial_errors") or []
            msg += f"；另有{len(errors)}个机场航线组合查询失败、尚未确认，必须明确说明，不得把当前结果称为所有机场的全部航班"
        if cached:
            msg += "（命中缓存，未消耗API次数）"
        msg += "。票价和余票实时变动，请以携程为准，已附携程链接"
        if not slim and query_status == "ok":
            msg += "。成功查询的航线未返回航班，请如实说明，不要凭记忆编造任何航班号、时刻或价格"
        return _ok({
            "from_city": from_city, "from_code": from_code,
            "to_city": to_city, "to_code": to_code,
            "date": date,
            "configured": data.get("configured", True),
            "ctrip_url": ctrip_url,
            "cached": cached,
            # 首个航班的航司官网页：前端识别到航司域名/飞常准会自动打开
            "page_url": _airline_page_url(slim[0]["flightno"]) if slim else (ctrip_url or ""),
            "flights": slim,
            "query_status": query_status,
            "partial_errors": data.get("partial_errors") or [],
            "total_count": route_total,
            "all_day_total": all_total,
            "departure_time_filter": day_period,
            "returned_count": len(slim),
            # 明确告知模型：本工具只查航班/给携程链接，没有也不可能产生订单
            "booking_status": "not_booked",
            "notice": "仅查询结果与携程购票链接，未预订、未下单、未出票；用户选定后只能引导其本人打开链接登录付款。",
        }, msg + "。仅查询，未预订（booking_status=not_booked）")
    except Exception as e:
        logger.exception("query_flights 失败")
        return _err(f"查机票失败：{e}")


# ── 实时航班状态：飞常准（延误 / 实时位置 / 准点率，真实数据，需 VARIFLIGHT_API_KEY）──
def _query_flight_status(args: Dict) -> str:
    flight_no = (args.get("flight_no") or "").strip().upper()
    date = (args.get("date") or "").strip()
    dep = (args.get("dep") or "").strip().upper()
    arr = (args.get("arr") or "").strip().upper()
    if not flight_no:
        return _err("查航班状态需要 flight_no（航班号，含航司二字码，如 MU5102）")
    try:
        from routes.flights import flight_status
        resp = flight_status(
            flight_no=flight_no,
            date=date or None,
            dep=dep or None,
            arr=arr or None,
        )
        data = resp.get("data", {}) if isinstance(resp, dict) else {}
    except Exception as e:
        logger.exception("query_flight_status 失败")
        return _err(f"查航班状态失败：{e}")

    if not data.get("configured", True):
        return _err(data.get("hint") or "未配置飞常准 VARIFLIGHT_API_KEY")

    # 开放数据兜底（飞常准没配 key / 余额不足 / 上游无数据时由路由层自动切过来）
    if data.get("source") == "open_adsb":
        detail_o = data.get("detail") or {}
        slim_o = {
            "flight_no": data.get("flight_no") or flight_no,
            "date": data.get("date"),
            "source": "open_adsb",
            "fallback_reason": data.get("fallback_reason") or "",
            "airline": detail_o.get("airline"),
            "dep": detail_o.get("dep"),
            "arr": detail_o.get("arr"),
            "dep_name": detail_o.get("dep_name"),
            "arr_name": detail_o.get("arr_name"),
            "dep_city": detail_o.get("dep_city"),
            "arr_city": detail_o.get("arr_city"),
            "status": detail_o.get("status"),
            "aircraft_type": detail_o.get("aircraft_type"),
            "aircraft_number": detail_o.get("aircraft_number"),
            "realtime_location": data.get("realtime_location"),
            "remaining_km": data.get("remaining_km"),
            "eta_minutes": data.get("eta_minutes"),
            "spoken": data.get("spoken") or "",
            "limitations": data.get("limitations") or "",
            "cached": bool(data.get("cached", False)),
            "fetched_at": data.get("fetched_at"),
            "page_url": (data.get("page_url")
                         or (f"https://www.variflight.com/flight/{urllib.parse.quote(flight_no)}.html"
                             if flight_no else "")),
            "airline_page_url": _airline_page_url(flight_no),
        }
        msg_o = (
            "航班动态来自开放 ADS-B 数据（adsbdb 航线 + adsb.lol 实时位置，真实实时、免 key）。"
            "请直接按 spoken 字段播报，位置/高度/时速/剩余距离都是接口真实值；"
            "eta_minutes 是按当前地速估算的，必须说成「估算」。"
            "登机口、延误、准点率开放数据没有，limitations 里写了原因，"
            "必须如实告诉用户查不到，绝不能编造。"
        )
        return _ok(slim_o, msg_o)

    if data.get("error"):
        return _err(str(data["error"]))

    detail = data.get("detail") or {}
    loc = data.get("realtime_location")
    punct = data.get("punctuality") or {}
    slim = {
        "flight_no": data.get("flight_no") or detail.get("flight_no") or flight_no,
        "date": data.get("date"),
        "airline": detail.get("airline"),
        "dep": detail.get("dep"),
        "arr": detail.get("arr"),
        "dep_terminal": detail.get("dep_terminal"),
        "arr_terminal": detail.get("arr_terminal"),
        "scheduled_dep": detail.get("scheduled_dep"),
        "actual_dep": detail.get("actual_dep"),
        "scheduled_arr": detail.get("scheduled_arr"),
        "actual_arr": detail.get("actual_arr"),
        "status": detail.get("status"),
        "checkin_counter": detail.get("checkin_counter"),
        "gate": detail.get("gate"),
        "aircraft_type": detail.get("aircraft_type"),
        "aircraft_number": detail.get("aircraft_number"),
        "on_time_rate": punct.get("on_time_rate") if isinstance(punct, dict) else None,
        "realtime_location": loc,
        "cached": bool(data.get("cached", False)),
        "credits_used": data.get("credits_used", 0),
        "fetched_at": data.get("fetched_at"),
        # 飞常准该航班实时动态页（看轨迹/延误最直观）+ 对应航司官网，
        # 两者域名（variflight / 各航司）均在 agent.py 与前端的开链白名单中。
        "page_url": (f"https://www.variflight.com/flight/{urllib.parse.quote(flight_no)}.html"
                     if flight_no else ""),
        "airline_page_url": _airline_page_url(flight_no),
    }
    msg = ("航班状态来自飞常准（真实数据）。以上字段均为接口真实返回，"
           "缺失项请如实告知用户暂无数据，切勿编造；状态/位置有缓存，可提示 fetched_at。")
    return _ok(slim, msg)


# 中国天气网（weather.com.cn）城市代码 → 打开官网对应城市页用。
# 覆盖常用城市；未命中回退官网首页，天气数据仍由 Open-Meteo 朗读，不影响主功能。
_WEATHER_CN_CODES: Dict[str, str] = {
    "北京": "101010100", "上海": "101020100", "广州": "101280101",
    "深圳": "101280601", "杭州": "101210101", "南京": "101190101",
    "苏州": "101190401", "成都": "101270101", "重庆": "101040100",
    "武汉": "101200101", "长沙": "101250101", "西安": "101110101",
    "天津": "101030100", "郑州": "101180101", "济南": "101120101",
    "青岛": "101120201", "合肥": "101220101", "厦门": "101230201",
    "福州": "101230101", "南昌": "101240101", "沈阳": "101070101",
    "大连": "101070201", "哈尔滨": "101050101", "长春": "101060101",
    "石家庄": "101090101", "太原": "101100101", "昆明": "101290101",
    "贵阳": "101260101", "南宁": "101300101", "海口": "101310101",
    "兰州": "101160101", "西宁": "101150101", "银川": "101170101",
    "乌鲁木齐": "101130101", "拉萨": "101140101", "呼和浩特": "101080101",
}


def _weather_cn_page_url(city: str, target_date: str = "") -> str:
    """城市 → 中国天气网官网页面 URL（未命中回退首页）。"""
    code = _WEATHER_CN_CODES.get((city or "").strip())
    if code:
        # 中国天气网 15 日预报页覆盖未来日期；实时页只适合今天。
        if target_date and target_date != date_cls.today().isoformat():
            return f"https://www.weather.com.cn/weather15d/{code}.shtml"
        return f"https://www.weather.com.cn/weather1d/{code}.shtml"
    return "https://www.weather.com.cn/"


def _resolve_weather_date(value: Any) -> tuple[str, int]:
    """返回 (目标日期, 距今天数)。空值/今天走实时；明天等走逐日预报。"""
    today = date_cls.today()
    raw = str(value or "").strip()
    if not raw or raw in ("今天", "今日", "现在", "当前"):
        return today.isoformat(), 0
    if raw in ("明天", "明日"):
        offset = 1
    elif raw in ("后天",):
        offset = 2
    elif raw in ("大后天",):
        offset = 3
    else:
        try:
            target = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("天气日期需为 YYYY-MM-DD、今天、明天或后天")
        offset = (target - today).days
    if offset < 0 or offset > 15:
        raise ValueError("只能查询今天起未来 15 天内的天气")
    return (today + timedelta(days=offset)).isoformat(), offset


# ── 天气：Open-Meteo 实时数据（免 key，真实）─────────────────────────
def _query_weather(args: Dict, session_id: str = "") -> str:
    try:
        target_date, day_offset = _resolve_weather_date(args.get("date"))
    except ValueError as e:
        return _err(str(e))
    city = (args.get("city") or "").strip()
    if not city and session_id:
        # 用户只说「今天天气怎么样」时默认查当前城市；没有定位才让 Agent 追问。
        # 不用全国热词或 IP 猜测城市，避免把异地查询悄悄改写成当前城市。
        from agent.session_store import get_session_location
        loc = get_session_location(session_id) or {}
        city = (loc.get("city") or "").strip()
        if not city and loc.get("lat") is not None and loc.get("lon") is not None:
            try:
                from agent.map_tools import get_city
                city = (get_city(loc["lat"], loc["lon"]) or "").strip()
            except Exception:
                logger.debug("天气查询反查当前城市失败", exc_info=True)
    if not city:
        return _err("查天气需要 city（城市名）；无法获取当前城市时请询问用户所在城市")
    # 城市 → 经纬度：先查内置表，再地理编码
    lat = lon = None
    try:
        from agenda.weather import CITY_GEO
        if city in CITY_GEO:
            lat, lon = CITY_GEO[city]
    except Exception:
        pass
    if lat is None:
        try:
            from agent.map_tools import geocode
            g = geocode(city)
            if g:
                lat, lon = g["lat"], g["lon"]
        except Exception as e:
            logger.warning(f"天气地理编码失败 {city}: {e}")
    if lat is None:
        return _err(f"没查到「{city}」的位置，请确认城市名")
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset,uv_index_max"
           f"&timezone=Asia%2FShanghai&forecast_days={min(16, day_offset + 1)}")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "voice-calendar/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8-sig"))
    except Exception as e:
        logger.exception("天气请求失败")
        return _err(f"获取{city}天气失败：{e}")
    cur = d.get("current", {}) or {}
    daily = d.get("daily", {}) or {}
    times = daily.get("time") or []
    try:
        day_index = times.index(target_date)
    except ValueError:
        day_index = day_offset if day_offset < len(times) else None
    if day_index is None or day_index >= len(times):
        return _err(f"{city}暂时没有 {target_date} 的预报，请稍后重试")

    def daily_value(name: str):
        values = daily.get(name) or []
        return values[day_index] if day_index < len(values) else None

    day_cond = _WMO_CN.get(daily_value("weather_code"), "未知")
    high = daily_value("temperature_2m_max")
    low = daily_value("temperature_2m_min")
    precip = daily_value("precipitation_probability_max")
    data = {
        "city": city,
        "target_date": target_date,
        "is_forecast": day_offset > 0,
        "updated_at": cur.get("time"),
        "condition": day_cond,
        "high": high,
        "low": low,
        "precip_prob": precip,
        # 保留旧字段，避免既有播报/前端读取断裂；未来日期时它们也指向目标日。
        "today_high": high,
        "today_low": low,
        "today_precip_prob": precip,
        "today_condition": day_cond,
        "unit": "℃",
        # 中国天气网官网对应城市页：前端识别到 weather.com.cn 会自动用浏览器打开，
        # 用户可边听小伴念、边看官网页面（未命中城市编码时回退官网首页）。
        "page_url": _weather_cn_page_url(city, target_date),
    }
    data["sunrise"] = daily_value("sunrise")
    data["sunset"] = daily_value("sunset")
    data["uv_index_max"] = daily_value("uv_index_max")

    # 用户只问「今天穿什么」时不该念半分钟天气：直接给一句穿衣指令。
    focus = (args.get("focus") or "").strip().lower()
    if focus == "clothing":
        try:
            from agenda.weather import clothing_hint
            hint = clothing_hint(low, precip)
        except Exception:
            hint = ""
        if hint:
            return _ok({"city": city, "clothing": hint, "low": low, "precip_prob": precip}, hint)
        return _err(f"暂时没拿到 {city} 的温度，过一会儿再问我穿什么")

    if day_offset == 0:
        data.update({
            "temperature": cur.get("temperature_2m"),
            "feels_like": cur.get("apparent_temperature"),
            "condition": _WMO_CN.get(cur.get("weather_code"), day_cond),
            "humidity": cur.get("relative_humidity_2m"),
            "wind_speed": cur.get("wind_speed_10m"),
        })
        msg = f"{city}今天实时天气：{data['condition']}，{data['temperature']}度，体感{data['feels_like']}度"
        # 天黑提醒：视障与老年用户最怕天色暗下来后路况看不清，日落时间由 Open-Meteo 每日更新。
        try:
            from agenda.weather import dark_hint
            hint = dark_hint(data.get("sunset") or "")
            if hint:
                msg += "；" + hint
        except Exception:
            logger.debug("日落提醒生成失败", exc_info=True)

        # 未来 3 小时降水：比"全天降水概率"更贴近"我现在出门要不要带伞"。
        try:
            hurl = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                    "&hourly=precipitation_probability&forecast_hours=4&timezone=Asia%2FShanghai")
            hreq = urllib.request.Request(hurl, headers={"User-Agent": "voice-calendar/1.0"})
            with urllib.request.urlopen(hreq, timeout=8) as hr:
                hd = json.loads(hr.read().decode("utf-8-sig"))
            probs = [p for p in (((hd.get("hourly") or {}).get("precipitation_probability")) or [])
                     if isinstance(p, (int, float))]
            if probs:
                # 第 0 个是当前整点，出门看的是接下来几小时
                window = probs[1:4] or probs
                peak = int(max(window))
                data["precip_next_3h"] = peak
                if peak >= 50:
                    msg += f"；未来3小时降水概率最高 {peak}%，出门记得带伞"
                elif peak >= 30:
                    msg += f"；未来3小时可能有雨（{peak}%），带把伞更稳妥"
        except Exception:
            logger.debug("未来3小时降水获取失败", exc_info=True)

        # 紫外线：老人皮肤敏感、视障用户不方便自己看天色，晒伤/中暑要提前提醒。
        uv = data.get("uv_index_max")
        if isinstance(uv, (int, float)) and uv >= 6:
            data["uv_index_max"] = uv
            msg += f"；紫外线较强（指数 {round(uv)}），注意防晒"
        # 空气质量（实时，免 key）：只对"今天/现在"有意义，历史或未来日期不查。
        try:
            from agenda.weather import fetch_air_quality
            air = fetch_air_quality(lat, lon, timeout=6)
        except Exception:
            air = None
        if air:
            data["air_quality"] = air
            msg += f"；空气质量{air['category']}"
            if air.get("pm2_5") is not None:
                msg += f"（PM2.5 {air['pm2_5']}）"
            if air.get("hint"):
                msg += f"，{air['hint']}"
    else:
        msg = f"{city}{target_date}天气预报：{day_cond}，{low}到{high}度，降水概率{precip}%"
    return _ok(data, msg)


# ── 公交换乘规划：说人话的「怎么坐公交/地铁去某地」 ────────────────────
_NEWS_CACHE: Dict[str, Any] = {"at": 0.0, "data": None}
_NEWS_TTL_S = 600.0   # 新闻热点 10 分钟内复用：首次联网 10~24s，之后秒回


def _news_cached(now: float = None) -> Any:
    """返回仍在有效期内的新闻缓存（text/items/source_count/generated_at/method），无则 None。"""
    import time as _time
    now = now if now is not None else _time.time()
    data = _NEWS_CACHE.get("data")
    if data and (now - float(_NEWS_CACHE.get("at") or 0.0)) < _NEWS_TTL_S:
        return data
    return None


def _clipboard_text() -> str:
    """用 Windows 原生剪贴板 API 读文本，零第三方依赖（不装 pyperclip）。

    64 位下必须显式声明 restype/argtypes：GetClipboardData 返回值默认按 c_int
    截断，直接 wstring_at 会 access violation。
    """
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    if not user32.OpenClipboard(None):
        return ""
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _read_clipboard(args: Dict, session_id: str = "") -> str:
    """朗读剪贴板里的文字。

    视障用户复制一段文字后没法"看"，只能把它念出来；有些程序还不支持朗读，
    这是最直接的出口。
    """
    try:
        text = (_clipboard_text() or "").strip()
    except Exception as e:
        logger.warning("读剪贴板失败: %s", e)
        return _err(f"读剪贴板失败：{e}")

    if not text:
        return _err("剪贴板里现在没有文字。先复制一段文字再问我")

    total = len(text)
    if total > 800:
        text = text[:800] + "……后面还有很长，先说前面这些"
    return _ok({"chars": total}, "你刚才复制的是：" + text)


def _query_system_health(args: Dict, session_id: str = "") -> str:
    """自检电脑状态：内存/CPU/电量/磁盘。

    老人和视障用户遇到"电脑变卡了"根本不知道是内存满了、CPU 在忙、还是快没电了，
    只会反复问我"怎么这么慢"。这里直接用 psutil 读，给一句能照做的结论。
    """
    try:
        import psutil
    except Exception as e:
        return _err(f"系统信息读取不可用：{e}")

    try:
        mem = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=0.4)
        parts = []

        if mem.percent >= 88:
            parts.append(f"内存快满了（{mem.percent:.0f}%），关掉几个不用的程序、尤其是浏览器标签，会明显变快")
        elif mem.percent >= 75:
            parts.append(f"内存用得比较多（{mem.percent:.0f}%），卡的话可以先关几个程序")

        if cpu >= 85:
            parts.append(f"CPU 正在忙（{cpu:.0f}%），可能是后台在跑任务，等一会儿再看")

        battery = None
        try:
            battery = psutil.sensors_battery()
        except Exception:
            battery = None
        if battery is not None and not battery.power_plugged:
            pct = int(round(battery.percent))
            if pct <= 15:
                parts.append(f"电量只剩 {pct}%，现在就要充电，不然会突然关机")
            elif pct <= 35:
                parts.append(f"电量 {pct}%，记得带充电器")

        disk_note = ""
        try:
            du = psutil.disk_usage("C:\\")
            if du.percent >= 92:
                disk_note = f"C 盘只剩 {du.free / (1024**3):.1f}G，快满了，要清理一下"
        except Exception:
            pass
        if disk_note:
            parts.append(disk_note)

        if not parts:
            parts.append(f"电脑状态挺好：内存 {mem.percent:.0f}%，CPU {cpu:.0f}%，没有拖慢的地方")

        return _ok({"memory_percent": round(mem.percent, 1), "cpu_percent": round(cpu, 1),
                    "battery_percent": (int(round(battery.percent)) if battery else None),
                    "hints": parts},
                   "；".join(parts))
    except Exception as e:
        logger.warning("系统自检失败: %s", e)
        return _err(f"系统自检失败：{e}")


# 控件类型的中文说法（pywinauto 给的是英文类型名，直接念出来视障用户听不懂）
_CTRL_TYPE_CN = {
    "Button": "按钮", "Edit": "输入框", "Text": "文字", "Hyperlink": "链接",
    "CheckBox": "复选框", "RadioButton": "单选框", "ComboBox": "下拉框",
    "ListItem": "列表项", "List": "列表", "MenuItem": "菜单项", "MenuBar": "菜单栏",
    "TabItem": "标签页", "Document": "文档", "Image": "图片", "Pane": "面板",
    "Group": "分组", "TreeItem": "树节点", "Slider": "滑块", "ScrollBar": "滚动条",
    "StatusBar": "状态栏", "ToolBar": "工具栏", "Window": "窗口",
    "SplitButton": "拆分按钮", "DataItem": "数据项", "HeaderItem": "表头",
    "ProgressBar": "进度条",
}


def _where_of(cy: float, cx: float, width: int, height: int) -> str:
    """把屏幕坐标换成「上方偏左」这种能听懂的方位（控件树和 OCR 两条路共用）。"""
    ry = cy / height if height else 0.5
    rx = cx / width if width else 0.5
    ry = min(max(ry, 0.0), 1.0)
    rx = min(max(rx, 0.0), 1.0)
    v = "上方" if ry < 0.34 else ("中间" if ry < 0.67 else "下方")
    hz = "偏左" if rx < 0.34 else ("居中" if rx < 0.67 else "偏右")
    return v if hz == "居中" else (hz if v == "中间" else v + hz)


def _physical_screen_size():
    """屏幕物理尺寸 + 原点（必须和 UIA 控件坐标是同一套坐标系）。

    不能直接信 GetSystemMetrics：实测这台机器 150% 缩放、进程 DPI 不感知时它给
    1707x1067 逻辑像素，而 UIA 控件坐标是 2560x1600 物理像素，直接拿它算方位会
    整体偏右下。所以优先取 UIA 桌面窗口的矩形（必然和控件坐标同源），
    拿不到再退回 GetSystemMetrics。

    Returns: (width, height, origin_x, origin_y)
    """
    try:
        import ctypes
        from pywinauto import Desktop

        hwnd = ctypes.windll.user32.GetDesktopWindow()
        r = Desktop(backend="uia").window(handle=hwnd).rectangle()
        w, h = int(r.right - r.left), int(r.bottom - r.top)
        if w > 100 and h > 100:
            return w, h, int(r.left), int(r.top)
    except Exception as e:
        logger.debug("取 UIA 桌面矩形失败，退回 GetSystemMetrics: %s", e)
    try:
        import ctypes
        u = ctypes.windll.user32
        return (int(u.GetSystemMetrics(0)) or 1920,
                int(u.GetSystemMetrics(1)) or 1080, 0, 0)
    except Exception:
        return 1920, 1080, 0, 0


def _find_by_control_tree(keyword: str) -> Optional[str]:
    """先用 UIAutomation 控件树找字（纯只读，绝不点击任何东西）。

    命中 → 返回 _ok(...)（source=control_tree）。
    没命中 / 控件树不可用 → 返回 None，交给截屏 OCR 兜底
    （文字画在图片、画布、视频里时，控件树里没有名字，只有 OCR 看得见）。
    """
    try:
        from agent.control_tree import list_active_window_controls
    except Exception as e:
        logger.debug("找字：控件树模块不可用: %s", e)
        return None

    try:
        res = list_active_window_controls(max_depth=10, max_controls=400,
                                          timeout_ms=1500, with_rect=True)
    except Exception as e:
        logger.warning("找字：控件树扫描异常: %s", e)
        return None
    if not res.get("ok"):
        logger.info("找字：控件树不可用（%s），回退截屏识别", res.get("error"))
        return None

    needle = keyword.replace(" ", "").lower()
    hits = []
    for c in res.get("controls") or []:
        name = (c.get("name") or "").strip()
        if not name or needle not in name.replace(" ", "").lower():
            continue
        rect = c.get("rect")
        if not rect or len(rect) != 4:
            continue
        try:
            left, top, right, bottom = [float(v) for v in rect]
        except Exception:
            continue
        if right <= left or bottom <= top:  # 面积为 0 的隐藏/占位控件不算
            continue
        hits.append(((top + bottom) / 2, (left + right) / 2, name, c.get("type") or ""))

    if not hits:
        return None

    try:
        width, height, ox, oy = _physical_screen_size()
    except Exception:
        width, height, ox, oy = 1920, 1080, 0, 0

    hits.sort(key=lambda h: (h[0], h[1]))
    parts = []
    for cy, cx, name, ctype in hits[:3]:
        cn = _CTRL_TYPE_CN.get(ctype, "")
        label = f"「{name}」{cn}" if cn else f"「{name}」"
        parts.append(f"{label}在屏幕{_where_of(cy - oy, cx - ox, width, height)}")
    more = f"，另外还有 {len(hits) - 3} 处" if len(hits) > 3 else ""
    title = (res.get("window_title") or "").strip()
    head = f"在「{title}」窗口里找到 {len(hits)} 处" if title else f"找到 {len(hits)} 处"
    return _ok({"keyword": keyword, "matches": len(hits), "positions": parts,
                "source": "control_tree", "window_title": title},
               f"{head}：" + "；".join(parts) + more)


def _find_on_screen(args: Dict, session_id: str = "") -> str:
    """在当前屏幕上找包含指定文字的块，并说出它在屏幕什么位置。

    视障用户听整屏朗读后仍不知道「确定」按钮在哪——他们需要的是方位。
    两条路：
      ① UIAutomation 控件树（pywinauto，只读）：读窗口里每个控件的真实名字和坐标，
         快、准、不会把「确定」认成「确走」，还知道它是个按钮还是输入框；
      ② 截屏 + 本地 OCR（RapidOCR，免 key）：控件树里没名字时兜底
         （文字在图片/画布/视频里）。
    """
    keyword = (args.get("keyword") or "").strip()
    if not keyword:
        return _err("告诉我要在屏幕上找什么字，比如「确定」「提交」「登录」")

    # ① 控件树优先：命中就直接说方位，不截屏
    uia = _find_by_control_tree(keyword)
    if uia is not None:
        return uia

    try:
        from PIL import ImageGrab
        import numpy as np
    except Exception as e:
        return _err(f"屏幕截图不可用（{e}），窗口控件里也没找到「{keyword}」")

    try:
        img = ImageGrab.grab()
        width, height = img.size
        arr = np.array(img)
    except Exception as e:
        logger.warning("截屏失败: %s", e)
        return _err("没能截到屏幕（可能被系统阻止），稍后再试")

    try:
        from routes.vision import _get_ocr, ocr_missing_reason
    except Exception as e:
        # 2026-12-29：原来这里和「OCR 抛异常」共用一句「稍后再试」，
        # 缺依赖时用户会一直重试，永远等不到。必须把「没装好」和「这次出错」分开说。
        logger.warning("找字：视觉模块加载失败: %s", e)
        return _err(f"屏幕文字识别模块没加载上（{e}）。重新安装声行可以修复，其他功能不受影响")

    ocr = _get_ocr()
    if ocr is None:
        reason = ocr_missing_reason()
        logger.warning("找字：OCR 组件缺失: %s", reason)
        return _err(f"这台电脑的屏幕文字识别组件没装好（{reason}），"
                    f"而窗口控件里也没找到「{keyword}」。重新安装声行可以修复，其他功能不受影响")

    try:
        result, _ = ocr(arr)
    except Exception as e:
        logger.warning("找字 OCR 失败: %s", e)
        return _err(f"这次屏幕文字识别出错了（{e}），稍后再试")

    if not result:
        return _err(f"窗口控件和截屏认字都看过了：控件里没找到「{keyword}」，"
                    f"截屏里也没认出任何文字。可能字还没显示出来，或者屏幕上是纯图片")

    needle = keyword.replace(" ", "").lower()
    hits = []
    for item in result:
        try:
            box, text = item[0], str(item[1])
        except (IndexError, TypeError):
            continue
        if needle not in text.replace(" ", "").lower():
            continue
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            hits.append((sum(ys) / len(ys), sum(xs) / len(xs), text))
        except Exception:
            continue

    if not hits:
        return _err(f"屏幕上没找到「{keyword}」。窗口控件和截屏认字都看过了，"
                    f"可能字不一样，或者还没显示出来")

    # 上→下、左→右，最多说 3 处
    hits.sort(key=lambda h: (h[0], h[1]))
    parts = []
    for cy, cx, text in hits[:3]:
        parts.append(f"「{text}」在屏幕{_where_of(cy, cx, width, height)}")
    more = f"，另外还有 {len(hits) - 3} 处" if len(hits) > 3 else ""
    return _ok({"keyword": keyword, "matches": len(hits), "positions": parts,
                "source": "ocr"},
               "；".join(parts) + more)


def _run_async(coro, timeout: float = 90.0):
    """在同步工具 handler 里跑 async 协程。已在事件循环里时放到新线程，
    否则 asyncio.run 会报 "loop already running"。"""
    import asyncio
    import concurrent.futures
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(asyncio.run, coro).result(timeout=timeout)


def _describe_screen(args: Dict, session_id: str = "") -> str:
    """截当前屏幕，用视觉模型用几句话描述界面。

    和 find_on_screen 互补：find_on_screen 找某个字并给方位；describe_screen 说清
    「这是什么软件/页面、最关键的信息是什么、现在能做什么」——读屏念完一堆文字后，
    视障用户往往还是不知道这界面在干嘛。截图与编码在后端完成，不依赖前端传图。
    """
    try:
        import io
        import base64
        from PIL import Image, ImageGrab
    except Exception as e:
        return _err(f"屏幕截图不可用：{e}")

    try:
        img = ImageGrab.grab()
        if img.width > 1280:
            ratio = 1280.0 / img.width
            img = img.resize((1280, int(img.height * ratio)), Image.LANCZOS)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        logger.warning(f"屏幕描述截屏失败: {e}")
        return _err("没能截到屏幕（可能被系统阻止），稍后再试")

    question = (args.get("question") or "").strip()
    prompt = (
        "你是视障用户的屏幕解说员。用 2 到 4 句中文口语说清三件事："
        "①这是哪个软件或什么页面；②最关键的一条信息是什么；③用户现在可以做什么操作。"
        "不要逐条念菜单文字，不要用 Markdown 和编号列表，不要编造屏幕上没有的内容；看不清就直说看不清。"
        + (f"用户特别想知道的是：{question}" if question else "")
    )
    try:
        from agent.llm import chat_with_image
        text = _run_async(chat_with_image(b64, prompt, max_tokens=320, temperature=0.2))
    except Exception as e:
        logger.warning(f"屏幕描述失败: {e}")
        return _err("屏幕描述暂时用不了（需要视觉模型密钥且能联网）。可以先让我帮你在屏幕上找某个字")
    text = (text or "").strip()
    if not text:
        return _err("没能描述出屏幕内容，稍后再试")
    return _ok({"question": question, "desc": text}, text)


def _departure_brief(args: Dict, session_id: str = "") -> str:
    """出门前一句话说清：天气、穿什么、带不带伞、空气、天黑、今日日程。

    视障用户出门前最烦的是连问五遍；这里一次串起来，只播报一段。
    """
    from datetime import date as _date

    city = (args.get("city") or "").strip()
    if not city and session_id:
        try:
            from agent.session_store import get_session_location
            loc = get_session_location(session_id) or {}
            city = loc.get("city") or ""
            if not city:
                # 前端只传 address（如「武汉市」），从中匹配 CITY_GEO 认识的城市名，
                # 免得模型忘了传 city 就直接失败、还得再问一遍用户。
                addr = (loc.get("address") or "").strip()
                if addr:
                    from agenda.weather import CITY_GEO
                    for name in CITY_GEO:
                        if name in addr:
                            city = name
                            break
        except Exception:
            city = ""
    if not city:
        return _err("告诉我你在哪个城市（比如「我在武汉」），我再给你出门简报")

    try:
        from agenda.weather import (fetch_departure_weather, clothing_hint,
                                    fetch_air_quality, aqi_category, dark_hint)
    except Exception as e:
        return _err(f"天气模块不可用：{e}")

    w = fetch_departure_weather(city)
    if not w:
        return _err(f"暂时拿不到{city}的天气，过一会儿再问我")

    low, high, p = w.get("low"), w.get("high"), w.get("precip_prob")
    parts = []

    temp_txt = ""
    try:
        if low is not None and high is not None:
            temp_txt = f"{int(round(float(low)))} 到 {int(round(float(high)))} 度"
    except Exception:
        temp_txt = ""
    head = f"{city}今天"
    if temp_txt:
        head += "，" + temp_txt
    cond = w.get("condition")
    if cond and cond != "未知":
        head += "，" + str(cond)
    parts.append(head + "。")

    cl = clothing_hint(low, p)
    if cl:
        parts.append(f"建议{cl}。")

    try:
        pv = float(p) if p is not None else 0.0
    except (TypeError, ValueError):
        pv = 0.0
    if pv >= 40:
        parts.append(f"降水概率 {int(pv)}%，记得带伞。")
    else:
        parts.append(f"降水概率 {int(pv)}%，不用带伞。")

    try:
        uv = float(w.get("uv_index_max"))
        if uv >= 6:
            parts.append("紫外线强，戴帽子。")
    except (TypeError, ValueError):
        pass

    aq = fetch_air_quality(w.get("lat"), w.get("lon"))
    if aq and aq.get("aqi") is not None:
        name, hint = aqi_category(aq.get("aqi"))
        line = f"空气{name}"
        if hint:
            line += f"，{hint}"
        parts.append(line + "。")

    dh = dark_hint(w.get("sunset") or "")
    if dh:
        parts.append(dh)

    try:
        from crud import get_events_by_date
        rows = get_events_by_date(_date.today().isoformat()) or []
        if rows:
            briefs = []
            for r in rows[:3]:
                t = (r.get("event_time") or "")[:5]
                title = r.get("title")
                briefs.append(f"{t} {title}" if t else str(title))
            tail = "等" if len(rows) > 3 else ""
            parts.append(f"今天有 {len(rows)} 个日程：" + "；".join(briefs) + tail + "。")
        else:
            parts.append("今天没有日程。")
    except Exception:
        pass

    text = "".join(parts)
    return _ok({"city": city, "date": w.get("date"), "text": text}, text)


def _next_up(args: Dict, session_id: str = "") -> str:
    """我现在该干嘛：报下一件日程 + 还剩多久；今天完了就看明天第一件。

    老人和视障最常问的不是「今天有什么」，而是「我下一步干什么」。
    日程表没有地点字段，所以不假装算通勤时间，只说时刻与剩余时间。
    """
    from datetime import datetime as _dt, date as _date, timedelta as _td

    try:
        from crud import get_events_by_date
    except Exception as e:
        return _err(f"日程库不可用：{e}")

    now = _dt.now()
    now_txt = now.strftime("%H:%M")
    today = _date.today().isoformat()

    try:
        rows = get_events_by_date(today) or []
    except Exception as e:
        return _err(f"读日程失败：{e}")

    upcoming = []
    for r in rows:
        t = (r.get("event_time") or "")[:5]
        try:
            dt = _dt.strptime(f"{today} {t}", "%Y-%m-%d %H:%M")
        except Exception:
            continue
        if dt >= now:
            upcoming.append((dt, r))
    upcoming.sort(key=lambda x: x[0])

    if upcoming:
        dt, r = upcoming[0]
        mins = int((dt - now).total_seconds() // 60)
        left = (f"{mins // 60} 小时 {mins % 60} 分钟" if mins >= 60 else f"{mins} 分钟")
        text = f"现在是 {now_txt}。下一件事是 {dt.strftime('%H:%M')} 的「{r.get('title')}」，还有 {left}。"
        rest = len(upcoming) - 1
        if rest > 0:
            text += f" 今天后面还有 {rest} 件。"
        if mins <= 30:
            text += " 快开始了，先准备一下。"
        return _ok({"now": now_txt, "next_time": dt.strftime("%H:%M"),
                    "next_title": r.get("title"), "minutes_left": mins}, text)

    tomorrow = (_date.today() + _td(days=1)).isoformat()
    try:
        trows = [r for r in (get_events_by_date(tomorrow) or []) if r.get("event_time")]
    except Exception:
        trows = []
    if trows:
        trows.sort(key=lambda r: (r.get("event_time") or ""))
        first = trows[0]
        text = (f"现在是 {now_txt}。今天的安排已经过完了。"
                f"明天第一件是 {(first.get('event_time') or '')[:5]} 的「{first.get('title')}」。")
        return _ok({"now": now_txt, "tomorrow_first": first.get("title")}, text)

    return _ok({"now": now_txt, "text": "今天和明天都没有日程，可以安心休息。"},
               f"现在是 {now_txt}。今天和明天都没有日程，可以安心休息。")


def _read_file(args: Dict, session_id: str = "") -> str:
    """念一个本地文件里的文字（视障收到通知、文档要听）。

    文本类直接读（自动试 utf-8/gbk），HTML 去标签，图片走已有本地 OCR。
    PDF / Word 走 file_readers（pypdf → PyMuPDF 兜底 / python-docx，全部离线）：
    2026-12-29 之前这里对 PDF、Word 一律回「暂时读不了」，而解析库早就装在包里，
    属于功能当摆设；现在真读，读不了时如实说原因（组件没装好 / 加密 / 损坏 / 扫描件）。
    """
    import os

    path = (args.get("path") or "").strip().strip('"').strip("'")
    if not path:
        clip = _clipboard_text()
        cand = (clip or "").strip().strip('"')
        if cand and os.path.exists(cand):
            path = cand
        else:
            return _err("告诉我文件路径，或者先把文件路径复制到剪贴板，再说「念念这个文件」")
    if not os.path.exists(path):
        return _err(f"没找到这个文件：{path}")

    ext = os.path.splitext(path)[1].lower()
    limit = 1500
    note = ""
    doc_meta: Dict = {}

    if ext in (".txt", ".md", ".csv", ".json", ".log", ".ini", ".yaml", ".yml",
               ".html", ".htm", ".xml", ".py", ".js", ".css", ".bat", ".ps1"):
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                with open(path, encoding=enc) as f:
                    text = f.read()
                break
            except UnicodeDecodeError:
                continue
            except Exception as e:
                return _err(f"读文件失败：{e}")
        if not text:
            return _err("这个文件的编码认不出来，或者内容是空的")
        if ext in (".html", ".htm", ".xml"):
            text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>", " ", text)
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{2,}", "\n", text)
    elif ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"):
        try:
            from PIL import Image
            import numpy as np
        except Exception as e:
            logger.warning(f"读图片：图像库缺失: {e}")
            return _err(f"读图片需要的图像库没装好（{e}），重新安装声行可以修复")
        try:
            from routes.vision import _get_ocr, ocr_missing_reason
            ocr = _get_ocr()
        except Exception as e:
            logger.warning(f"读图片：视觉模块加载失败: {e}")
            return _err(f"图片文字识别模块没加载上（{e}）。重新安装声行可以修复，其他功能不受影响")
        if ocr is None:
            return _err(f"这台电脑的图片文字识别组件没装好（{ocr_missing_reason()}）。重新安装声行可以修复")
        try:
            arr = np.array(Image.open(path).convert("RGB"))
        except Exception as e:
            logger.warning(f"读图片：打开失败: {e}")
            return _err(f"这张图片打不开（{e}），可能文件损坏了")
        try:
            result, _ = ocr(arr)
            text = "".join(str(it[1]) for it in (result or []) if len(it) > 1)
        except Exception as e:
            logger.warning(f"读图片 OCR 失败: {e}")
            return _err(f"识别这张图片时出错了（{e}），稍后再试")
        if not text.strip():
            # 图片里没认出文字：可能是二维码（截图/海报/收款码）→ 本地 OpenCV 解码后当成内容念出来
            try:
                from routes.vision import _decode_qr_bytes
                with open(path, "rb") as _qf:
                    qr = _decode_qr_bytes(_qf.read())
            except Exception as e:
                logger.warning(f"读图片二维码失败: {e}")
                qr = None
            if qr:
                text = f"二维码内容是：{qr}"
        if not text.strip():
            return _err("这张图片里没认出文字")
    elif ext in (".pdf", ".docx", ".doc"):
        try:
            from file_readers import read_document
        except Exception as e:
            logger.warning(f"读文档：解析模块加载失败: {e}")
            return _err(f"文档解析模块没加载上（{e}）。重新安装声行可以修复，其他功能不受影响")
        res = read_document(path)
        if not res.get("ok"):
            return _err(res.get("error") or "这个文档我读不了，稍后再试")
        text = res.get("text") or ""
        note = res.get("note") or ""
        doc_meta = {"kind": res.get("kind"), "engine": res.get("engine"),
                    "pages": res.get("pages"), "pages_read": res.get("pages_read")}
    else:
        return _err(f"不认识这种文件类型（{ext}）")

    text = (text or "").strip()
    total = len(text)
    if total > limit:
        spoken = text[:limit]
        tail = f"文件一共 {total} 字，先念前 {limit} 字。后面还有，需要的话让我接着念。"
    else:
        spoken = text
        tail = ""
    name = os.path.basename(path)
    head = f"这个文件叫「{name}」" + (f"（{note}）" if note else "")
    msg = f"{head}，内容是：{spoken}" + (f"（{tail}）" if tail else "")
    payload = {"path": path, "chars": total, "spoken_chars": len(spoken),
               "truncated": total > limit, "text": spoken}
    if doc_meta:
        payload.update(doc_meta)
    return _ok(payload, msg)


def _find_file(args: Dict, session_id: str = "") -> str:
    """在常用目录里找文件（视障用户「我文件放哪了」）。

    默认搜索根由 search_roots 解析：注册表里的真实桌面/文档/下载/图片 → ~/… 兜底 →
    OneDrive → 声行数据目录 → 用户自定义根。
    （2026-12-29 实测：原来写死 ~/Desktop，在桌面被重定向到 E:\\my_desktop 的机器上
    会直接「没找到」——功能在，但当摆设。）
    限时 6 秒、跳过隐藏与依赖目录、最多下探 8 层，避免全盘 rglob 卡住电脑。
    返回前 5 个命中，并说明找到几个。
    """
    import os
    import time

    from search_roots import all_roots, describe_roots

    name = (args.get("name") or "").strip().strip('"').strip("'")
    if not name:
        return _err("告诉我要找的文件名或其中几个字，比如「会议纪要」")
    needle = name.lower()

    root_arg = (args.get("root") or "").strip().strip('"')
    if root_arg:
        if not os.path.isdir(root_arg):
            return _err(f"「{root_arg}」这个目录不存在，换个位置告诉我，或者只说文件名让我在常用目录里找")
        bases = [root_arg]
        searched = os.path.basename(root_arg.rstrip("\\/")) or root_arg
    else:
        bases = all_roots()
        if not bases:
            return _err("没找到可搜索的常用目录（桌面、文档、下载都不在这台电脑上）。"
                        "告诉我文件大概在哪个文件夹，我以后固定去那儿找")
        searched = describe_roots(bases)

    skip_dirs = {"node_modules", ".venv", "venv", "__pycache__", ".git", "AppData",
                 "dist", "dist-electron", ".cache", "site-packages"}
    MAX_DEPTH = 8
    deadline = time.time() + 6.0
    hits = []
    truncated = False

    for base in bases:
        if len(hits) >= 5 or time.time() > deadline:
            break
        base_depth = base.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(base):
            if len(hits) >= 5 or time.time() > deadline:
                truncated = True
                break
            depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
            if depth >= MAX_DEPTH:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in dirnames
                               if not d.startswith(".") and d not in skip_dirs]
                # 文件夹名字也算命中：视障用户常问「我的封面设计放哪了」，
                # 那是个文件夹，里面的文件名不一定带这几个字
                for d in dirnames:
                    if needle in d.lower():
                        full = os.path.join(dirpath, d)
                        try:
                            rel = os.path.relpath(full, os.path.expanduser("~"))
                        except ValueError:
                            rel = full
                        hits.append((d, rel, -1))
                        if len(hits) >= 5:
                            break
                if len(hits) >= 5:
                    break
            for f in filenames:
                if needle in f.lower():
                    full = os.path.join(dirpath, f)
                    try:
                        size = os.path.getsize(full)
                    except Exception:
                        size = 0
                    # relpath 在跨盘符时抛 ValueError（path is on mount 'D:'）
                    try:
                        rel = os.path.relpath(full, os.path.expanduser("~"))
                    except ValueError:
                        rel = full
                    hits.append((f, rel, size))
                    if len(hits) >= 5:
                        break

    if not hits:
        return _err(
            f"在{searched}里没找到名字含「{name}」的文件。"
            "可以把大概位置告诉我（比如「在 D 盘的项目文件夹」）；"
            "也可以直接说「以后找文件也去某个文件夹找」，我把它加进常用搜索目录"
        )

    parts = []
    for f, rel, size in hits[:5]:
        if size < 0:
            parts.append(f"文件夹「{f}」（在 {rel}）")
            continue
        kb = size / 1024.0
        size_txt = f"{kb / 1024:.1f} MB" if kb > 1024 else f"{int(kb)} KB"
        parts.append(f"「{f}」（{size_txt}，在 {rel}）")
    more = "，可能还有更多" if truncated else ""
    msg = f"找到 {len(hits)} 个：" + "；".join(parts) + more + "。要念哪个就把路径告诉我。"
    return _ok({"keyword": name, "count": len(hits), "searched": searched,
                "files": [{"name": f, "rel_path": r, "bytes": max(s, 0), "is_dir": s < 0}
                          for f, r, s in hits]}, msg)


def _search_history(args: Dict, session_id: str = "") -> str:
    """翻以前的对话（跨会话长期记忆）。"""
    from agent.session_memory import is_enabled, search as _search_history

    if not is_enabled():
        return _err("翻以前对话这个功能现在关着")
    q = (args.get("query") or "").strip()
    if not q:
        return _err("告诉我你想找以前聊过的什么内容，比如「上次说的那个车站」")
    try:
        limit = int(args.get("limit") or 4)
    except Exception:
        limit = 4
    rows = _search_history(q, limit=max(1, min(limit, 8)), exclude_session=session_id)
    if not rows:
        return _err(f"以前的对话里没找到和「{q}」有关的内容")

    parts = []
    for r in rows:
        who = "你说" if r["role"] == "user" else "我答"
        parts.append(f"{r['when']}{who}「{r['snippet']}」")
    return _ok({"query": q, "count": len(rows), "items": rows},
               f"找到 {len(rows)} 条：" + "；".join(parts))


def _add_search_root(args: Dict, session_id: str = "") -> str:
    """把一个文件夹加进「找文件」的常驻搜索目录。"""
    from search_roots import add_custom_root

    path = (args.get("path") or "").strip()
    if not path:
        return _err("告诉我目录的完整路径，比如 D:\\项目资料")
    res = add_custom_root(path, (args.get("label") or "").strip())
    if not res.get("ok"):
        return _err(res.get("error") or "加不进去")
    already = "（这个目录之前就加过了）" if res.get("already") else ""
    return _ok({"path": res["path"], "label": res.get("label") or "",
                "total": res.get("total"), "roots": res.get("roots")},
               f"好，以后找文件也会去「{res['path']}」里找{already}。现在一共搜 {res.get('total')} 个目录。")


def _remove_search_root(args: Dict, session_id: str = "") -> str:
    """把一个文件夹从「找文件」的常驻搜索目录里去掉。"""
    from search_roots import remove_custom_root

    path = (args.get("path") or "").strip()
    if not path:
        return _err("告诉我要去掉哪个目录的完整路径")
    res = remove_custom_root(path)
    if not res.get("ok"):
        return _err(res.get("error") or "删不掉")
    return _ok({"path": res["path"], "total": res.get("total"), "roots": res.get("roots")},
               f"已经把「{res['path']}」从常用搜索目录里去掉了，现在一共搜 {res.get('total')} 个目录。")


def _query_news(args: Dict, session_id: str = "") -> str:
    """朗读今日时事热点。底层 news_service 已做来源约束 + RSS 兜底，这里只做工具层封装 + 缓存。"""
    import time as _time

    cached = _news_cached()
    if cached:
        return _ok({"source_count": cached.get("source_count"),
                    "generated_at": cached.get("generated_at")}, cached.get("text") or "")

    try:
        from news_service import get_hotspots
    except Exception as e:
        logger.warning("新闻模块不可用: %s", e)
        return _err("新闻服务暂时不可用")
    try:
        data = get_hotspots() or {}
        text = (data.get("text") or "").strip()
        if not text:
            return _err("今天暂时没取到可核实的新闻，过一会儿再问我")
        payload = {k: data.get(k) for k in
                   ("text", "items", "source_count", "generated_at", "method")}
        _NEWS_CACHE.update({"at": _time.time(), "data": payload})
        return _ok({"source_count": payload.get("source_count"),
                    "generated_at": payload.get("generated_at")}, text)
    except Exception as e:
        logger.warning("新闻获取失败: %s", e)
        stale = _NEWS_CACHE.get("data") or {}
        if stale.get("text"):                # 联网失败但有旧内容，宁可念旧的
            return _ok({"source_count": stale.get("source_count"),
                        "generated_at": stale.get("generated_at"), "stale": True},
                       stale.get("text") or "")
        raw = str(e)
        # 评委机常常没配 key：绝不能把「ZHIPU_API_KEY」这种内部配置项念给用户听
        if any(k in raw for k in ("API Key", "API_KEY", "api key", "未授权", "授权", "额度")):
            return _err("现在拿不到新闻（网络或服务暂时不可用），过一会儿再问我")
        return _err(f"新闻暂时取不到：{e}")


def _query_bus_route(args: Dict, session_id: str = "") -> str:
    from agent.map_tools import geocode, get_city, transit_route, describe_transit
    from agent.session_store import get_session_location

    dest = (args.get("destination") or "").strip()
    origin = (args.get("origin") or "").strip()
    if not dest:
        return _err("请告诉我目的地，例如「从这去黄鹤楼怎么坐公交」")

    # 城市消歧：全国同名地名很多（"黄鹤楼"不指定城市会落到成都），必须先锚定城市。
    city = ""
    if session_id:
        try:
            loc0 = get_session_location(session_id) or {}
            city = (loc0.get("city") or "").strip()
        except Exception:
            logger.debug("获取定位城市失败", exc_info=True)

    # 起点：说了就用用户说的，没说用当前定位
    if origin:
        g0 = geocode(origin, city)
        if not g0:
            return _err(f"没查到起点「{origin}」的位置，换个说法试试")
        from_lat, from_lon = g0["lat"], g0["lon"]
    else:
        loc = get_session_location(session_id) if session_id else None
        if not loc:
            return _err("还不知道你在哪。请允许定位，或说「从武汉站出发」")
        from_lat, from_lon = loc["lat"], loc["lon"]

    # 起点坐标拿不到城市时，反查一次，保证终点消歧有依据
    if not city:
        try:
            city = get_city(from_lat, from_lon) or ""
        except Exception:
            logger.debug("换乘规划取城市失败", exc_info=True)

    g1 = geocode(dest, city)
    if not g1:
        return _err(f"没查到「{dest}」的位置")

    r = transit_route(from_lat, from_lon, g1["lat"], g1["lon"], city, city)
    if not r:
        return _err(f"没查到去「{dest}」的公交方案，可以说「导航去{dest}」改用驾车或打车")
    return _ok({
        **r,
        "from": origin or "当前位置",
        "to": dest,
        "city": city,
        "dest_lat": g1["lat"],
        "dest_lon": g1["lon"],
    }, describe_transit(r))


# ── 定位：读前端传来的用户当前位置 ──────────────────────────────────
def _get_location(args: Dict, session_id: str = "") -> str:
    from agent.session_store import get_session_location
    from agent.map_tools import reverse_geocode
    loc = get_session_location(session_id) if session_id else None
    if not loc:
        return _err("还没拿到你的位置。请在应用里允许定位权限，或直接说一个地名让我查。")
    lat, lon = loc["lat"], loc["lon"]
    address = loc.get("address") or ""
    if not address:
        try:
            address = reverse_geocode(lat, lon) or ""
            if address:
                loc["address"] = address
        except Exception:
            pass
    return _ok({
        "lat": lat, "lon": lon, "address": address,
    }, f"你当前在：{address or f'北纬{lat}东经{lon}'}")


# ── 周边/地点搜索：POI ──────────────────────────────────────────────
def _search_poi(args: Dict, session_id: str = "") -> str:
    keyword = (args.get("keyword") or "").strip()
    city = (args.get("city") or "").strip()
    if not keyword:
        return _err("搜索需要 keyword（要找什么，如「餐厅」「加油站」「厕所」「医院」）")
    lat = args.get("lat")
    lon = args.get("lon")
    if (lat is None or lon is None) and session_id:
        from agent.session_store import get_session_location
        loc = get_session_location(session_id)
        if loc:
            lat, lon = loc["lat"], loc["lon"]
    try:
        from agent.map_tools import search_poi as _search, search_map_url
        res = _search(keyword, city=city, lat=lat, lon=lon, limit=8)
    except Exception as e:
        logger.exception("search_poi 失败")
        return _err(f"搜索失败：{e}")
    pois = res.get("pois", [])
    slim = [{
        "name": p.get("name"),
        "address": (p.get("address") or "")[:60],
        "distance": p.get("distance"),
        "distance_text": p.get("distance_text") or "",
        "bearing": p.get("bearing") or "",
        "lat": p.get("lat"), "lon": p.get("lon"),
        "nav_url": p.get("nav_url"),
    } for p in pois]
    return _ok({
        "keyword": keyword, "city": city,
        "source": res.get("source"),
        "has_location": lat is not None,
        # 聚合搜索页放在 pois 之前：补链时同域名（uri.amap.com）去重会优先保留它，
        # 不会误补某个 POI 的导航链接，避免一次弹一堆导航。
        "page_url": search_map_url(keyword, city),
        "pois": slim,
    }, res.get("msg") or f"找到 {len(slim)} 个结果")


# ── 导航：生成高德导航链接（打开浏览器/高德 App，语音导航交给高德）──
def _geocode_place_with_fallback(place: str, city: str = ""):
    """查询地点；校门/校区未收录时回退到学校主体，并返回实际查询词。"""
    from agent.map_tools import geocode

    original = (place or "").strip()
    if not original:
        return None, original, False
    result = geocode(original, city=city) if city else geocode(original)
    if not result and city:
        result = geocode(original)
    if result:
        return result, original, False

    core = re.sub(r"(?:[东南西北中]门(?:口)?|正门|校门|门口)$", "", original).strip()
    if "大学" in core:
        core = core.split("大学", 1)[0] + "大学"
    elif "学院" in core:
        core = core.split("学院", 1)[0] + "学院"
    else:
        core = re.sub(r"[一-鿿]{2,8}校区$", "", core).strip()
    if len(core) < 4 or core == original:
        return None, original, False
    result = geocode(core, city=city) if city else geocode(core)
    if not result and city:
        result = geocode(core)
    return result, core, bool(result)


def _navigate_to(args: Dict, session_id: str = "") -> str:
    dest = (args.get("destination") or "").strip()
    origin = (args.get("origin") or "").strip()
    if not dest:
        return _err("导航需要 destination（要去哪，地名或地址）")
    raw_mode = str(args.get("mode") or "car").strip().lower()
    mode = {"driving": "car", "drive": "car", "驾车": "car", "开车": "car",
            "walking": "walk", "步行": "walk", "走路": "walk",
            "transit": "bus", "公交": "bus", "地铁": "bus",
            "riding": "ride", "cycling": "ride", "骑行": "ride", "骑车": "ride"}.get(raw_mode, raw_mode)
    if mode not in ("car", "walk", "bus", "ride"):
        mode = "car"
    # 城市用于地名消歧：如「东湖」优先在当前城市搜，避免跳到南昌东湖区。
    # 用户明确说出的 origin 优先于 IP/浏览器定位，不能再悄悄换回“我的位置”。
    from_lat = from_lon = None
    from_name = "我的位置"
    from_coord = None
    city = ""
    if session_id:
        from agent.session_store import get_session_location
        loc = get_session_location(session_id)
        if loc:
            from_lat, from_lon = loc["lat"], loc["lon"]
            city = (loc.get("city") or "").strip()
            if not city and from_lat is not None:
                try:
                    from agent.map_tools import get_city
                    city = (get_city(from_lat, from_lon) or "").strip()
                    if city:
                        loc["city"] = city   # 缓存到会话，下次直接用
                except Exception:
                    pass
    try:
        from agent.map_tools import geocode, navigation_url
        origin_query = origin
        if origin:
            og, origin_query, origin_approximate = _geocode_place_with_fallback(origin, city)
            if not og:
                return _err(f"没查到起点「{origin}」的位置，请把起点说得更具体一些（例如加上城市或校区名）")
            from_lat, from_lon = og["lat"], og["lon"]
            resolved_origin = (og.get("name") or origin_query).strip() or origin_query
            from_name = (
                f"{origin_query}（原说法：{origin}）"
                if origin_query != origin else resolved_origin
            )
            from_coord = "gaode" if og.get("source") == "amap" else "wgs84"
            if not city:
                try:
                    from agent.map_tools import get_city
                    city = (get_city(from_lat, from_lon) or "").strip()
                except Exception:
                    pass
        g = geocode(dest, city=city)
        if not g and city:
            g = geocode(dest)   # 限定城市没查到，放宽到全国再试一次
    except Exception as e:
        logger.exception("导航地理编码失败")
        return _err(f"找不到「{dest}」的位置：{e}")
    if not g:
        return _err(f"没查到「{dest}」的位置，请换个说法")
    coord = "gaode" if g.get("source") == "amap" else "wgs84"
    nav_url = navigation_url(g["lat"], g["lon"], dest,
                             from_lat=from_lat, from_lon=from_lon, coord=coord, mode=mode,
                             from_name=from_name, from_coord=from_coord)
    # 驾车路线估算仅适用于 car；步行/公交/骑行不能报“开车大约多久”。
    distance_km = duration_min = None
    if mode == "car" and from_lat is not None and from_lon is not None:
        try:
            from agent.map_tools import driving_route
            route = driving_route(from_lat, from_lon, g["lat"], g["lon"])
        except Exception:
            route = None
        if route and route.get("distance_m"):
            distance_km = round(route["distance_m"] / 1000, 1)
            duration_min = max(1, round(route["duration_s"] / 60))
    mode_label = {"car": "驾车", "walk": "步行", "bus": "公交", "ride": "骑行"}[mode]
    origin_approximate = bool(origin and origin_query != origin)
    msg = f"已生成{mode_label}导航链接，会帮你打开高德导航，听着高德的语音播报走就行"
    if origin_approximate:
        msg = f"地图暂未收录「{origin}」，起点已先定位到{origin_query}主体。" + msg
    if distance_km is not None:
        duration_label = "步行" if mode == "walk" else "开车"
        msg = f"到{dest}约【{distance_km}公里】，{duration_label}大约【{duration_min}分钟】。" + msg
    return _ok({
        "destination": dest,
        "origin": origin,
        "origin_query": origin_query if origin else "",
        "origin_approximate": origin_approximate,
        "from_name": from_name,
        "mode": mode,
        "address": g.get("address"),
        "lat": g["lat"], "lon": g["lon"],
        "from_here": from_lat is not None,
        "city": city,
        "distance_km": distance_km,
        "duration_min": duration_min,
        "nav_url": nav_url,
    }, msg)


# ── 语音校正位置：用户说「我在XX」时锚定到精确 POI，解决桌面 IP 定位不准 ──
def _set_location(args: Dict, session_id: str = "") -> str:
    address = (args.get("address") or "").strip()
    if not address:
        return _err("设置位置需要 address（地名或地址，如「武汉工程大学武昌校区」）")
    if not session_id:
        return _err("没有会话信息，无法保存位置")
    try:
        from agent.map_tools import geocode, reverse_geocode, get_city
        from agent.session_store import get_session_location
        # 先用当前定位的城市限定地理编码，避免「光谷广场」锚定到外地同名地点
        cur_city = ""
        loc = get_session_location(session_id)
        if loc:
            cur_city = (loc.get("city") or "").strip()
            if not cur_city and loc.get("lat") is not None:
                try:
                    cur_city = (get_city(loc["lat"], loc["lon"]) or "").strip()
                    if cur_city:
                        loc["city"] = cur_city
                except Exception:
                    pass
        g, resolved_query, approximate = _geocode_place_with_fallback(address, cur_city)
        if not g:
            return _err(f"没查到「{address}」的位置，请换个更具体的说法（比如加上城市或校区名）")
        lat, lon = g["lat"], g["lon"]
        full_addr = (g.get("address") or "").strip() or resolved_query
        if approximate:
            full_addr = f"{resolved_query}（你说的是{address}，已定位到地点主体）"
        city = ""
        # 逆地理补全详细地址 + 城市（城市供后续地名消歧）
        try:
            r = reverse_geocode(lat, lon)
            if r:
                full_addr = r
            city = (get_city(lat, lon) or "").strip()
        except Exception:
            pass
        if approximate and "已定位到地点主体" not in full_addr:
            full_addr = f"{full_addr}（你说的是{address}，已定位到{resolved_query}主体）"
        from agent.session_store import pin_session_location
        pin_session_location(session_id, lat, lon, full_addr, city)
        return _ok({
            "lat": lat, "lon": lon, "address": full_addr, "city": city,
            "pinned": True,
        }, f"好的，已把你的位置设为：{full_addr}。之后附近搜索和导航都会从这里出发，直到你说新的位置。")
    except Exception as e:
        logger.exception("set_location 失败")
        return _err(f"设置位置失败：{e}")


def _remember(args: Dict) -> str:
    category = (args.get("category") or "").strip()
    key = (args.get("key") or "").strip()
    value = (args.get("value") or "").strip()
    content = (args.get("content") or args.get("text") or "").strip()

    # 如果 LLM 只传了 content（自然语言），自动拆成 key/value
    # 例：content="小明生日是6月1号" → key="小明生日" value="6月1号"
    if content and (not key or not value):
        key, value = _split_content_to_key_value(content)

    if not key or not value:
        return _err("记住一条信息需要 key 和 value（或 content 自然语言）")
    try:
        from agent.memory import remember
        ok = remember(category, key, value)
        if not ok:
            return _err("保存记忆失败：key 或 value 为空")
        return _ok({"category": category or "other", "key": key, "value": value},
                   f"已记住：{key} = {value}")
    except Exception as e:
        logger.exception("remember 失败")
        return _err(f"保存记忆失败：{e}")


def _split_content_to_key_value(text: str) -> tuple[str, str]:
    """把自然语言记忆内容拆成 key=value。

    支持的模式：
    - "X 是 Y" / "X 为 Y" / "X = Y" / "X：Y"
    - "我喜欢 X" / "我常用 X" → key=用户偏好, value=X
    - "家在 X" / "公司在 X" → key=地点, value=X
    - 都不匹配 → key=content 前10字, value=全文
    """
    import re
    text = text.strip()

    # 1. 显式分隔符：是/为/=/:/：
    for sep in ["是", "为", "=", "：", ":"]:
        if sep in text:
            parts = text.split(sep, 1)
            k, v = parts[0].strip().rstrip("，,。."), parts[1].strip()
            if k and v and len(v) <= 100:
                return k, v

    # 2. 偏好模式：我喜欢/我偏好/我爱/常用
    pref_match = re.match(r"(我(?:喜欢|偏好|爱|常用|习惯)(?:用|要)?)(.+)", text)
    if pref_match:
        return "用户偏好", pref_match.group(2).strip()

    # 3. 地点模式：家在/公司在/住在
    loc_match = re.match(r"(家|公司|住)(?:在|是)(.+)", text)
    if loc_match:
        return f"{loc_match.group(1)}的位置", loc_match.group(2).strip()

    # 4. 兜底：key 取前 10 字 + "等信息"，value 全文
    key = text[:10].rstrip("，,。. ") + ("…" if len(text) > 10 else "")
    return key, text


def _recall(args: Dict) -> str:
    category = (args.get("category") or "").strip() or None
    key = (args.get("key") or "").strip() or None
    query = (args.get("query") or "").strip() or None
    try:
        from agent.memory import recall
        rows = recall(category=category, key=key, query=query)
        return _ok({"count": len(rows), "items": rows},
                   f"找到 {len(rows)} 条相关记忆")
    except Exception as e:
        logger.exception("recall 失败")
        return _err(f"读取记忆失败：{e}")


# ════════════════════════════════════════════════════════════════════
# 工具 schema（OpenAI function-calling 格式）+ 注册表
# ════════════════════════════════════════════════════════════════════

_SCHEMAS: List[Dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "获取当前日期、时间、星期。凡涉及「今天/明天/下周/几点」等时间表达，必须先调用本工具确认当前时间再推算，禁止凭感觉猜时间。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_event",
            "description": "在日历中创建一条日程，会自动检查时段冲突。用户说「提醒我…」「帮我记一下…」「添加日程…」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "日程标题，如「部门开会」「去北京」。必填。"},
                    "event_date": {"type": "string", "description": "日期 YYYY-MM-DD。必填。"},
                    "event_time": {"type": "string", "description": "时间 HH:MM（24小时制）。必填。"},
                    "description": {"type": "string", "description": "备注，可空。"},
                    "category": {"type": "string", "description": "分类：work/travel/personal/other，默认 default。"},
                    "reminder": {"type": "boolean", "description": "是否到点提醒，默认 true。"},
                    "force": {"type": "boolean", "description": "时段冲突时是否强制创建，默认 false。仅当用户明确确认接受冲突后才设 true。"},
                },
                "required": ["title", "event_date", "event_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_events",
            "description": "查询日程。可按某天/某月/日期范围/关键词查询；不传参则返回全部。用户问「我今天有什么安排」「下周的日程」「有没有开会」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "某一天 YYYY-MM-DD。"},
                    "year": {"type": "integer", "description": "年份，配合 month 查整月。"},
                    "month": {"type": "integer", "description": "月份 1-12，配合 year。"},
                    "start_date": {"type": "string", "description": "范围起 YYYY-MM-DD，配合 end_date。"},
                    "end_date": {"type": "string", "description": "范围止 YYYY-MM-DD，配合 start_date。"},
                    "keyword": {"type": "string", "description": "标题关键词模糊搜索。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_event",
            "description": "修改一条日程。必须先 query_events 拿到 event_id。改日期/时间会重新检查冲突。",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "integer", "description": "要修改的日程 ID。必填。"},
                    "title": {"type": "string"},
                    "event_date": {"type": "string", "description": "YYYY-MM-DD"},
                    "event_time": {"type": "string", "description": "HH:MM"},
                    "description": {"type": "string"},
                    "category": {"type": "string"},
                    "reminder": {"type": "boolean"},
                    "force": {"type": "boolean", "description": "冲突时是否强制修改，默认 false。"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_event",
            "description": "删除一条日程。必须先 query_events 拿到 event_id，且删除前必须向用户确认要删哪一条。",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "integer", "description": "要删除的日程 ID。必填。"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_trains",
            "description": "查询火车票余票，按天返回有余票的车次，每条含 12306 预订链接 deeplink。出发地/目的地传城市名或站名即可。用户问「查票」「买票」「北京到上海的火车」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "from_station": {"type": "string", "description": "出发城市或站名，如「北京」「北京南」。必填；但如果上一轮对话（用户说“改成高铁”“想坐飞机”“还是那趟”等）已明确提过出发地，可省略并从历史继承。"},
                    "to_station": {"type": "string", "description": "到达城市或站名。必填；但如果上一轮对话已明确提过，可省略并从历史继承。"},
                    "start_date": {"type": "string", "description": "出发日期 YYYY-MM-DD。必填；用户说今天/明天/后天时按本轮真实日期换算；如果上一轮对话已明确提过日期，可省略并从历史继承。完全没说过才追问。"},
                    "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD，查多天时传。"},
                    "train_type": {"type": "string", "description": "可选车型筛选：高铁/动车/普速。"},
                    "departure_time": {"type": "string", "description": "可选，但用户输入里说的时段（早上/早晨/上午→上午，中午，下午/傍晚→下午，晚上/夜间/今晚→晚上）必须提取填入此字段；不要追问用户时段——用户说过的就要用上。"},
                    "period": {"type": "string", "description": "（同上 departure_time，二选一，兼容旧 schema）可选时段：凌晨/早上/上午/中午/下午/傍晚/晚上/夜间。用户说了必须提取填，不要追问。"},
                },
                "required": ["from_station", "to_station", "start_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_flights",
            "description": "查询机票航班与参考票价，每条航班含携程预订链接 ctrip_url。出发/到达可传城市名、机场全名或机场三字码，自动转换。用户问「查机票」「飞上海的航班」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "from_city": {"type": "string", "description": "出发城市或机场，如「武汉」「武汉天河机场」「WUH」。必填；但如果上一轮对话已明确提过出发地，可省略并从历史继承。"},
                    "to_city": {"type": "string", "description": "到达城市或机场，如「成都天府机场」「TFU」。必填；但如果上一轮对话已明确提过，可省略并从历史继承。"},
                    "date": {"type": "string", "description": "出发日期 YYYY-MM-DD。必填；用户说今天/明天/后天时先按本轮真实日期换算；如果上一轮对话已明确提过日期，可省略并从历史继承。完全没说过才追问。"},
                    "departure_time": {"type": "string", "description": "可选，但用户输入里说的时段（早上/早晨/上午→上午，中午，下午/傍晚→下午，晚上/夜间/今晚→晚上）必须提取填入此字段；不要追问用户时段——用户说过的就要用上。"},
                },
                "required": ["from_city", "to_city", "date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_flight_status",
            "description": "查询某航班的实时飞行状态：计划/实际起降时刻、是否延误、值机柜台/登机口、机型、飞机注册号、准点率，以及飞机在空中时的实时位置（经纬度/高度）。优先数据源飞常准（真实数据）；飞常准没配 key、余额不足或查不到时，自动落到免 key 的开放 ADS-B 数据（adsbdb 航线 + adsb.lol 实时位置），此时只能给航线、现在在哪、高度/时速、离目的地还有多远，**没有**延误/登机口/准点率，必须如实说明。当用户问「MU5102 现在到哪了」「这个航班延误了吗」「航班准点率多少」「查飞机实时位置/追踪航班」时调用。需要航班号（如 MU5102），可选日期与起降机场三字码。",
            "parameters": {
                "type": "object",
                "properties": {
                    "flight_no": {"type": "string", "description": "航班号，含航司二字码，如 MU5102、CA1111。必填。"},
                    "date": {"type": "string", "description": "航班日期 YYYY-MM-DD，默认今天。"},
                    "dep": {"type": "string", "description": "出发机场三字码，如 PEK，可选，帮助精确定位。"},
                    "arr": {"type": "string", "description": "到达机场三字码，如 SHA，可选。"},
                },
                "required": ["flight_no"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_weather",
            "description": "查询某城市今天实时天气或未来日期预报（天气现象、高低温、降水概率）。数据来自 Open-Meteo。用户问「天气怎么样」「明天冷不冷」「后天会下雨吗」时调用。未说城市时可省略 city，由工具使用当前定位城市。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名，如「北京」「上海」。用户明确说了城市时填写；未说时省略，使用当前定位城市。"},
                    "date": {"type": "string", "description": "目标日期：今天/明天/后天/大后天，或 YYYY-MM-DD。省略表示今天；说明明天时必须传明天或具体日期，不得仍按今天查询。"},
                    "focus": {"type": "string", "description": "可选。用户只想知道「今天穿什么、穿多少、要不要加衣」时填 clothing：工具只返回一句穿衣指令（含带伞/防滑提示），不再念温度、空气质量、日落等完整播报。其余情况省略。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_workday",
            "description": "查询某天是不是工作日/法定节假日/调休补班（国务院官方节假日安排数据，含调休）。用户问「明天上班吗」「元旦放不放假」「这周六要不要补班」「国庆那天上不上班」时调用；不传 date 查今天。涉及具体日期先用 get_current_time 确认今天再推算。",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "目标日期 YYYY-MM-DD。省略表示今天。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_location",
            "description": "获取用户当前的位置（经纬度 + 地址）。位置由前端定位后传入。用户问「我在哪」「我现在在什么位置」，或附近搜索/导航需要起点时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_poi",
            "description": "搜索周边或指定地点的兴趣点（餐厅、加油站、厕所、医院、景点等）。不传坐标时自动用用户当前定位做附近搜索；传 city 则在该城市搜索。每条结果含导航链接 nav_url。用户问「附近有什么吃的」「哪有加油站」「北京有什么景点」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "要找什么，如「餐厅」「厕所」「加油站」「医院」「景点」。必填。"},
                    "city": {"type": "string", "description": "限定城市，可空；空则用当前定位附近搜。"},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "navigate_to",
            "description": "生成去某地的导航链接（高德导航），会自动帮用户打开浏览器或高德 App，语音导航由高德播报。用户说「导航去XX」「带我去XX」「怎么去XX」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "目的地，地名或地址，如「北京西站」「天安门」。必填。"},
                    "origin": {"type": "string", "description": "可选起点。用户说「我现在在XX」「从XX出发/去Y」时必须填XX；未说明起点时省略，使用当前定位。"},
                    "mode": {"type": "string", "enum": ["car", "walk", "bus", "ride"], "description": "出行方式：驾车car（默认）、步行walk、公交/地铁bus、骑行ride。用户明确说步行、坐公交、骑车时必须传对应值。"},
                },
                "required": ["destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_bus_route",
            "description": "查询两地之间的公交/地铁换乘方案（坐几路车、在哪上车下车、几站、多久、票价）。只播报方案、不打开地图。用户说「怎么坐公交去XX」「坐地铁去XX怎么走」「从XX到YY坐几路车」时调用；要走导航/打开地图用 navigate_to。",
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "目的地，地名或车站名，如「黄鹤楼」「武昌火车站」。必填。"},
                    "origin": {"type": "string", "description": "起点。用户说「从XX出发」「从XX去YY」时填XX；没说就省略，用当前定位。"},
                },
                "required": ["destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_news",
            "description": "朗读今天的重要时事热点（国内、国际、社会民生、科技，自动去重、最多 5 条、口语化播报）。用户说「念念今天的新闻」「今天有什么新闻」「最近有什么大事」时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_on_screen",
            "description": "在当前电脑屏幕上找包含某个字的文字，并说出它在屏幕的大致方位（上方/中间/下方、偏左/居中/偏右）。先读窗口控件树（快而准，还知道它是按钮还是输入框），没找到再截屏认字兜底。视障用户听完整屏朗读后仍不知道「确定」「提交」「登录」这类按钮在哪时调用。用户说「帮我找屏幕上的XX」「XX按钮在哪」「确定在哪」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "要找的文字，如「确定」「提交」「登录」「下一步」。必填。"},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_screen",
            "description": "截当前屏幕并用视觉模型说清「这是什么软件或页面、最关键的信息、现在能做什么」。用户说「我屏幕上是什么」「这界面是干嘛的」「帮我看看屏幕」「现在这个页面什么意思」时调用。和 find_on_screen 的区别：这个解释界面在干什么，那个找某个字的位置。",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "用户特别想知道的具体点，可省略，如「这个按钮是干嘛的」。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "departure_brief",
            "description": "出门前一站式简报：一次说清今天温度、穿什么、带不带伞、空气质量、几点天黑、今天有几个日程。用户说「出门前帮我理一下」「今天出门要注意什么」「我该准备点什么」「今天怎么样」时调用。比分别问天气/空气/日程更省事。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名，可省略（省略时用会话定位城市）。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "next_up",
            "description": "报下一件日程是几点、还有多久；今天过完就看明天第一件。用户说「我下一步该干嘛」「接下来有什么事」「还有多久」「下一件事是什么」「现在几点了要做什么」时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "念一个本地文件里的文字：支持 txt/md/csv/json/html 等文本文件、图片（本地 OCR）、PDF 和 Word（.docx/.doc，pypdf/PyMuPDF + python-docx，全部离线；扫描件 PDF 会用文字识别读前几页）。用户说「念念这个文件」「帮我读一下这个文档」「这个文件写了什么」时调用。如果它回「读不了」，要如实转述原因，不要说已经读出来了。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件完整路径。省略时尝试用剪贴板里的路径。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_file",
            "description": "在常用目录里找文件名包含某几个字的文件，返回位置和大小。常用目录是真实桌面/文档/下载/图片（读注册表，重定向过也能找对）、OneDrive、声行数据目录和用户自己加的目录。用户说「帮我找电脑里的XX文件」「我的XX放哪了」「找一下XX文档」时调用。只有 6 秒预算、最多下探 8 层，找不到就如实说找不到，并提示可以指定位置或把某个文件夹加进常用搜索目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "文件名或其中几个字，如「会议纪要」。必填。"},
                    "root": {"type": "string", "description": "指定从哪个目录找，可省略。必须是真实存在的目录。"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_history",
            "description": "翻以前的对话（跨会话长期记忆）。用户说「上次我们聊的那个…」「我之前问过的…还记得吗」「以前我说过什么」时调用。返回以前会话里与关键词相关的片段（带时间）。找不到就如实说没找到，不要编。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "要找的关键词或一句话，如「上次说的车站」。必填。"},
                    "limit": {"type": "integer", "description": "最多返回几条，默认 4，最多 8。"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_search_root",
            "description": "把一个文件夹加进「找文件」的常驻搜索目录，以后 find_file 也会去那里找。用户说「以后找文件也去 XX 找」「把 XX 文件夹加进常用搜索目录」「我的文件都在 XX 里」时调用。路径必须是真实存在的目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录完整路径，如 D:\\项目资料。必填。"},
                    "label": {"type": "string", "description": "可选，这个目录的通俗叫法，如「项目资料」。"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_search_root",
            "description": "把一个文件夹从「找文件」的常驻搜索目录里去掉。用户说「别再去 XX 找了」「把 XX 从常用搜索目录删掉」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "要移除的目录完整路径。必填。"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_system_health",
            "description": "自检这台电脑的状态：内存占用、CPU 占用、电量、C 盘空间，并给出能照做的建议。用户说「电脑怎么这么卡」「电脑好慢」「是不是要没电了」「内存满了吗」「帮我看看电脑状态」时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "朗读剪贴板里刚复制的文字。用户说「念念我刚复制的」「我刚才复制了什么」「把剪贴板念一下」时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_location",
            "description": "把用户当前位置校正/锚定到一个精确地点。桌面端没有 GPS，IP 定位只到区级、经常不准；当用户说「我在XX」「我的位置是XX」「我现在在XX门口」「定位不准，我其实在XX」，或附近搜索/导航结果明显偏离时，调用本工具把位置锚定到精确 POI。锚定后所有附近搜索和导航都从这里出发，直到用户说新的位置。",
            "parameters": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "用户所在的精确地名或地址，如「武汉工程大学武昌校区」「光谷广场地铁站」。必填。"},
                },
                "required": ["address"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": "把用户的一条长期信息记下来，跨会话保留。适用于：用户偏好（如「我喜欢靠窗」「播报简洁点」）、常去地点（如「我家在XX」「公司在XX」）、常用路线/车次（如「我常坐 G1 次北京南到上海虹桥」）、相关人物。当用户明确说出这类应长期记住的信息时调用；一次性的日程、临时问题不要记。已记住的信息下次对话会自动显示给你，不用重复记。",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "自然语言记忆内容（推荐），如「小明生日是6月1号」「我喜欢简洁播报」「家在朝阳门」。后端会自动拆成 key=value。"},
                    "category": {"type": "string", "description": "分类：preference(偏好)/location(地点)/route(路线车次)/person(人物)/other，默认 other。"},
                    "key": {"type": "string", "description": "记忆的键，简短描述，如「常用出发站」「家」「播报风格」。传 content 时自动生成，也可手动指定。"},
                    "value": {"type": "string", "description": "记忆的内容。传 content 时自动生成，也可手动指定。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall",
            "description": "查找之前记住的用户长期信息。需要用到用户偏好、常去地点、常用路线时调用（也可不调用——每次对话开始时已有的记忆会直接显示给你，recall 用于按关键词精确搜）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "按分类过滤：preference/location/route/person/other，可空。"},
                    "key": {"type": "string", "description": "按键精确匹配，可空。"},
                    "query": {"type": "string", "description": "关键词，在键和值里模糊搜，可空。"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_webpage",
            "description": "让应用打开一个网页并把正文读给用户听（在应用内嵌浏览器里加载、提取正文、语音朗读）。当用户说「读一下这个网页」「帮我读 XX 官网」「念一下这个页面」「这个网址写了什么」「读给我听」时调用。传完整 url（http/https 开头）。注意：天气/机票/火车/导航/附近搜索等已有专用工具，不要用这个工具去读它们的页面。",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "要朗读的完整网址，如 https://www.example.com。必填。"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_workflow",
            "description": "从用户录制的工作流里语义搜索匹配项（向量相似度）。当用户说「打开微信」「打开浏览器」「我录过的那个流程」「帮我找 XXX 工作流」时调用，找到就可以让 run_workflow 直接执行。找不到返回空列表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "自然语言描述，如「打开微信发消息」「浏览器搜索天气」"},
                    "limit": {"type": "integer", "default": 3, "description": "返回 top N，默认 3"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_workflow",
            "description": "执行一个已录制的工作流（用户之前录过的操作序列，如打开微信、搜索天气、发消息等）。先调 search_workflow 拿到 workflow_id，再把 id 传这里执行。执行在本机上同步跑（速度可调），前端会弹窗显示状态。",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "integer", "description": "search_workflow 返回的 workflow id"},
                    "speed": {"type": "number", "default": 1.0, "description": "回放速度倍率：0.5=慢放，1.0=正常，2.0=加速"},
                },
                "required": ["workflow_id"],
            },
        },
    },
]

# ── 读网页：标记一个 url 交给前端内嵌浏览器打开并朗读（Python 拿不到 DOM）──
def _read_webpage(args: Dict) -> str:
    url = (args.get("url") or "").strip()
    if not url:
        return _err("读网页需要 url（完整网址，如 https://www.example.com）")
    if not url.lower().startswith(("http://", "https://")):
        return _err("网址得是 http 或 https 开头的完整地址")
    return _ok(
        {"url": url, "page_url": url},
        "已把该网址交给前端阅读器：应用会打开页面、提取正文并朗读。"
        "你只需简短回应（如「好的，我来读一下这个页面」），绝不要自己编造页面内容——"
        "正文由前端阅读器真实提取后朗读。",
    )


# ── 工作流向量搜索 + 执行 ──
def _search_workflow(args: Dict) -> str:
    query = (args.get("query") or "").strip()
    limit = int(args.get("limit", 3))
    if not query:
        return _err("需要 query 参数（自然语言描述）")
    try:
        from workflow.storage import search_workflow as _sw
        rows = _sw(query, limit=limit)
        items = [
            {
                "id": r["id"],
                "name": r["name"],
                "description": r.get("description", "")[:60],
                "step_count": r.get("step_count", 0),
                "score": round(float(r.get("score", 0)), 3),
            }
            for r in rows
        ]
        return _ok(
            {"count": len(items), "items": items, "query": query},
            f"找到 {len(items)} 个匹配的工作流（向量搜索）",
        )
    except Exception as e:
        logger.exception("search_workflow 失败")
        return _err(f"搜索工作流失败: {e}")


def _run_workflow(args: Dict) -> str:
    wid = args.get("workflow_id")
    speed = float(args.get("speed", 1.0))
    if not wid:
        return _err("需要 workflow_id（先调 search_workflow 拿 id）")
    try:
        from workflow.storage import get_workflow
        from workflow.replayer import play_workflow
        wf = get_workflow(int(wid))
        if not wf:
            return _err(f"workflow #{wid} 不存在")
        if not wf.get("steps"):
            return _err(f"workflow #{wid} 没有录制步骤")
        # 异步执行（不阻塞 agent 响应）
        import threading
        def _do():
            try:
                play_workflow(int(wid), speed=speed)
            except Exception as _e:
                logger.exception(f"run_workflow #{wid} 失败: {_e}")
        threading.Thread(target=_do, daemon=True).start()
        return _ok(
            {"workflow_id": int(wid), "name": wf["name"], "step_count": wf["step_count"], "speed": speed},
            f"开始执行「{wf['name']}」（{wf['step_count']} 步，{speed}x 速度），执行完会给你结果。",
        )
    except Exception as e:
        logger.exception("run_workflow 失败")
        return _err(f"执行工作流失败: {e}")


# ── 工作日/节假日/调休：出门办事前先问「那天上不上班」 ────────────────
def _query_workday(args: Dict, session_id: str = "") -> str:
    """某天是不是工作日/法定节假日/调休补班（chinese-calendar 官方安排数据）。"""
    from datetime import datetime
    from agenda.workday import describe_day

    raw = str(args.get("date") or "").strip()
    if raw:
        try:
            d = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            return _err("日期格式要是 YYYY-MM-DD，比如 2027-01-01")
    else:
        d = datetime.now().date()
    info = describe_day(d)
    if not info.get("available"):
        return _err(info.get("text") or "这一天暂时查不了")
    return _ok(info, info["text"])


_HANDLERS: Dict[str, Callable] = {
    "get_current_time": _get_current_time,
    "create_event": _create_event,
    "query_events": _query_events,
    "update_event": _update_event,
    "delete_event": _delete_event,
    "query_trains": _query_trains,
    "query_flights": _query_flights,
    "query_flight_status": _query_flight_status,
    "query_weather": _query_weather,
    "query_workday": _query_workday,
    "get_location": _get_location,
    "search_poi": _search_poi,
    "navigate_to": _navigate_to,
    "query_bus_route": _query_bus_route,
    "query_news": _query_news,
    "find_on_screen": _find_on_screen,
    "describe_screen": _describe_screen,
    "departure_brief": _departure_brief,
    "next_up": _next_up,
    "read_file": _read_file,
    "find_file": _find_file,
    "search_history": _search_history,
    "add_search_root": _add_search_root,
    "remove_search_root": _remove_search_root,
    "query_system_health": _query_system_health,
    "read_clipboard": _read_clipboard,
    "set_location": _set_location,
    "remember": _remember,
    "recall": _recall,
    "read_webpage": _read_webpage,
    "search_workflow": _search_workflow,
    "run_workflow": _run_workflow,
}


def get_tools() -> List[Dict]:
    """返回给 LLM 的 function-calling 工具列表。"""
    return _SCHEMAS


def get_tool_names() -> List[str]:
    return list(_HANDLERS.keys())


# 工具函数名 → 普通人看得懂的中文显示名（对话里「调用了 N 个工具」面板用）
TOOL_LABELS: Dict[str, str] = {
    "get_current_time": "查看当前时间",
    "create_event": "添加日程提醒",
    "query_events": "查询日程",
    "update_event": "修改日程",
    "delete_event": "删除日程",
    "query_trains": "查询火车票",
    "query_flights": "查询机票",
    "query_flight_status": "查询航班动态",
    "query_weather": "查询天气",
    "query_workday": "查询工作日/节假日",
    "get_location": "查看我的位置",
    "search_poi": "搜索周边地点",
    "navigate_to": "开始导航",
    "query_bus_route": "查询公交路线",
    "query_news": "朗读今日新闻",
    "find_on_screen": "在屏幕上找字",
    "describe_screen": "描述屏幕内容",
    "departure_brief": "出门前简报",
    "next_up": "下一件事提醒",
    "read_file": "念本地文件",
    "find_file": "找电脑里的文件",
    "search_history": "翻以前的对话",
    "add_search_root": "添加常用搜索目录",
    "remove_search_root": "移除常用搜索目录",
    "query_system_health": "检查电脑状态",
    "read_clipboard": "朗读剪贴板",
    "set_location": "校正我的位置",
    "remember": "记住这条信息",
    "recall": "查找已记住的信息",
    "read_webpage": "朗读网页内容",
}


def get_tool_label(name: str) -> str:
    """返回工具的中文显示名，未注册则原样返回。"""
    return TOOL_LABELS.get(name, name)


def execute_tool(name: str, args: Dict, session_id: str = "") -> str:
    """执行工具，返回字符串结果（喂回 LLM）。未知工具返回错误描述。

    session_id 传给需要读取会话上下文的工具（如定位、附近搜索、导航起点）。
    """
    handler = _HANDLERS.get(name)
    if not handler:
        return _err(f"未知工具：{name}")
    try:
        params = inspect.signature(handler).parameters
        if "session_id" in params:
            return handler(args or {}, session_id)
        return handler(args or {})
    except Exception as e:
        logger.exception(f"工具 {name} 执行异常")
        return _err(f"工具 {name} 执行异常：{e}")

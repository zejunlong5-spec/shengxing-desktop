"""
出行探测 + 12306 订票计划（Day4）。

边界（重要，见文档 §3.5 / 附录 A）：
- 本模块只【生成计划 + 构造官方跳转】，绝不抓取、不代订、不存账号信息。
- 购票的实名登录 / 验证码 / 支付 / 选车次，全部在 12306 官方渠道由用户本人完成。
- 车站电报码与余票查询 URL 以 12306 现行页面为准；任何 deeplink 都配 manual_hint 兜底。

可扩展点（TrainSource）：
- 若将来接入【官方/有授权的合规时刻数据源】，可在 build_booking_plan 里把"候选车次"
  填进 outbound/return（保持上层不变）。默认实现不接任何抓取源。
"""

from datetime import datetime, timedelta
from urllib.parse import quote
from typing import List, Dict, Any, Optional, Tuple

# 城市/车站名 → (车站名, 12306 电报码)。示例集，按需扩展。
# 权威清单来自 12306 的 station_name.js，可定期抓取并缓存到本地表，
# 这里内置常用城市仅为开箱即用；命中不到的城市，from/to 站留空并提示用户在 12306 选择。
STATION_MAP: Dict[str, tuple] = {
    # 城市级别（优先匹配）
    "北京": ("北京南", "VNP"),
    "上海": ("上海虹桥", "AOH"),
    "广州": ("广州南", "IZQ"),
    "深圳": ("深圳北", "IOQ"),
    "杭州": ("杭州东", "HGH"),
    "南京": ("南京南", "NKH"),
    "苏州": ("苏州北", "OHH"),
    "成都": ("成都东", "ICW"),
    "重庆": ("重庆北", "CUW"),
    "武汉": ("武汉", "WHN"),
    "长沙": ("长沙南", "CWQ"),
    "西安": ("西安北", "EAY"),
    "天津": ("天津", "TJP"),
    "郑州": ("郑州东", "ZAF"),
    "济南": ("济南西", "JGK"),
    "青岛": ("青岛", "QDK"),
    "合肥": ("合肥南", "ENH"),
    "厦门": ("厦门北", "XKS"),
    "福州": ("福州", "FZS"),
    "南昌": ("南昌西", "NXG"),
    # 具体车站（精确匹配优先）
    "南京站": ("南京", "NJH"),
    "南京南站": ("南京南", "NKH"),
    "北京西站": ("北京西", "BXP"),
    "北京站": ("北京", "BJP"),
    "上海站": ("上海", "SHH"),
    "广州站": ("广州", "GZQ"),
    "杭州站": ("杭州", "HZH"),
    "苏州站": ("苏州", "SZH"),
}
CITY_NAMES = list(STATION_MAP.keys())

TRANSIT_BUFFER_MIN = 60   # 到站 → 会场缓冲（默认 1 小时）
DEFAULT_HOME_CITY = "北京"  # 与 orchestrator.DEFAULT_HOME_CITY 保持一致；语音缺失 from 时兜底
_DT = "%Y-%m-%d %H:%M"


def _dt(d: str, t: str) -> datetime:
    return datetime.strptime(f"{d} {t}", _DT)


def detect_trips(events: List[Dict[str, Any]], home_city: str) -> Dict[str, List[Dict[str, Any]]]:
    """
    扫描事件的 标题 + 描述 + 分类，命中"非 home_city 的已知城市"即归入该城市行程。
    一个事件只归一个城市（命中即 break），避免重复。
    """
    trips: Dict[str, List[Dict[str, Any]]] = {}
    cities = CITY_NAMES
    try:
        from crud import get_cities
        cities = [c.get("name") for c in get_cities("train") if c.get("name")]
        # 保留内置 key 中的具体站名匹配能力，同时加入全国城市。
        cities = list(dict.fromkeys(cities + CITY_NAMES))
    except Exception:
        pass
    # 长名称优先，避免“武汉”抢先匹配“武汉东”等具体地点。
    cities = sorted(cities, key=len, reverse=True)
    for e in events:
        text = f"{e.get('title', '')} {e.get('description', '')} {e.get('category', '')}"
        for city in cities:
            if not city or city == home_city or city.endswith("站"):
                continue
            if city in text:
                trips.setdefault(city, []).append(e)
                break
    return trips


def leftticket_url(from_name: str, from_code: str,
                   to_name: str, to_code: str, date: str) -> str:
    """
    构造 12306 余票查询页的 best-effort 跳转链接。
    注意：12306 页面参数格式可能变化，必须以现行页面为准；调用方务必保留 manual_hint 兜底。
    缺电报码时退回 12306 首页（让用户自行检索）。
    """
    if not (from_code and to_code):
        return "https://www.12306.cn/"
    # 只对站名编码，逗号与电报码保持原样（与前端 AgendaPanel legDeeplink 对齐）。
    # 若整串编码，逗号会变成 %2C，12306 页面不还原，站名后多显示 %2C。
    fs = f"{quote(from_name)},{from_code}"
    ts = f"{quote(to_name)},{to_code}"
    return ("https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
            f"&fs={fs}&ts={ts}&date={date}&flag=N,N,Y")


def _resolve_station_data(name: str) -> Dict[str, Any]:
    """统一解析城市/具体车站/电报码；主要城市保留内置枢纽默认站。"""
    from crud import get_station_by_code, resolve_station_query, _station_city

    raw = str(name or "").strip()
    if len(raw) == 3 and raw.isascii() and raw.isalpha():
        from crud import _STATION_CODE_ALIASES
        code = _STATION_CODE_ALIASES.get(raw.upper(), raw.upper())
        row = get_station_by_code(code)
        if row and row.get("station_type") != "train":
            row = None
        if row:
            row = dict(row)
            row["city"] = _station_city(row)
            return {"status": "station", "query": raw, "selected": row, "candidates": [row]}

    result = resolve_station_query(name, station_type="train")
    if result.get("status") == "city":
        city = (result.get("selected") or {}).get("city") or name
        mapped = STATION_MAP.get(name) or STATION_MAP.get(city)
        if mapped and mapped[1]:
            selected = dict(result.get("selected") or {})
            selected.update({"station_name": mapped[0], "station_code": mapped[1], "city": city})
            result["selected"] = selected
        return result
    if result.get("status") == "not_found" and name in STATION_MAP:
        sname, code = STATION_MAP[name]
        return {
            "status": "station", "query": name,
            "selected": {"station_name": sname, "station_code": code, "city": name},
            "candidates": [],
        }
    return result


def _station_of(city: str) -> tuple:
    """返回 (站名, 电报码)；城市用默认枢纽，具体站名不会被城市覆盖。"""
    try:
        result = _resolve_station_data(city)
        selected = result.get("selected") or {}
        if selected.get("station_code"):
            return (selected.get("station_name") or city, selected["station_code"])
    except Exception:
        pass
    if city in STATION_MAP:
        return STATION_MAP[city]
    return (f"{city}（请在 12306 选择车站）", "")


def _city_link_station(city: str) -> tuple:
    """城市级“订票计划”展示/跳转用车站。

    与 _station_of 的数据查询语义不同：12306 对大城市按城市聚合，查询用默认
    枢纽码也能返回全城车次；但订票计划是给用户看的搜索条件，若把“北京”写成
    “北京南 VNP”，用户点进去会发现出发/到达站被悄悄换掉。因此优先选站名正好
    等于城市名的主站（北京→北京 BJP）；若该城市没有同名车站，则如实使用默认
    枢纽的真实站名，保证名称与电报码一致。
    """
    try:
        result = _resolve_station_data(city)
        if result.get("status") == "city":
            selected = result.get("selected") or {}
            city_name = selected.get("city") or city
            for row in result.get("candidates") or []:
                if row.get("station_code") and (row.get("station_name") or "") == city_name:
                    return (city_name, row["station_code"])
            if selected.get("station_code"):
                return (selected.get("station_name") or city, selected["station_code"])
    except Exception:
        pass
    return _station_of(city)


# ── Day5 §12.2：站 → 城 反查（供手动 trip 推算出发城，喂天气）──────────────
_STATION_TO_CITY: Optional[Dict[str, str]] = None


def station_to_city(station_name: str) -> Optional[str]:
    """
    '上海虹桥' → '上海'。用于手动 trip：从出发站反推出发城，再查该城天气（§11）。
    反查不到 → None（天气将退化为中性 60，不影响筛选，见 §11.3）。
    """
    global _STATION_TO_CITY
    if _STATION_TO_CITY is None:
        _STATION_TO_CITY = {}
        # 仅用城市级条目建反向索引（key 不以"站"结尾）
        # 例："上海": ("上海虹桥","AOH") → _STATION_TO_CITY["上海虹桥"] = "上海"
        for city, (sta, code) in STATION_MAP.items():
            if not city.endswith("站"):
                _STATION_TO_CITY[sta] = city
    # 精确命中
    if station_name in _STATION_TO_CITY:
        return _STATION_TO_CITY[station_name]
    # 模糊：去掉方位后缀（虹桥/北/东/南/西）再试
    for sta, city in _STATION_TO_CITY.items():
        if station_name and (station_name in sta or sta in station_name):
            return city
    return None


# ── Day5 语音增强：站名/城市名统一解析 ───────────────────────────────
def resolve_station(name: str) -> Tuple[str, str, str]:
    """
    将城市名或站名统一解析为 (站名, 城市名, 电报码)。

    解析顺序：
      1. STATION_MAP key 精确匹配（"上海"/"南京南站"）
      2. STATION_MAP value 匹配（"上海虹桥" 出现在 value 中）
      3. _station_of() DB 兜底
      4. 未知 → (name, name, "")

    示例：
        "上海"     → ("上海虹桥", "上海", "AOH")
        "上海虹桥"  → ("上海虹桥", "上海", "AOH")
        "南京南站"  → ("南京南", "南京", "NKH")
        "火星站"    → ("火星站", "火星站", "")
    """
    if not name:
        return ("", "", "")

    result = _resolve_station_data(name)
    selected = result.get("selected") or {}
    code = selected.get("station_code") or ""
    if code:
        sta = selected.get("station_name") or name
        city = selected.get("city") or station_to_city(sta) or name
        return (sta, city, code)

    # 歧义/未知保留原文，由查票入口返回候选或明确错误，不猜测。
    return (name, name, "")


# ── Day5 §12.4：路线枚举（直达 + 中转）──────────────────────────────────
def enumerate_routes(from_city: str, to_city: str, date: str,
                     source=None, from_station: str = "", to_station: str = "") -> List[Dict[str, Any]]:
    """
    枚举 from_city → to_city 在指定日期的路线（直达 + 中转）。

    参数：
        from_city : 出发城市名（天气/归类）
        to_city   : 目的城市名
        from_station / to_station : 可选的具体站名，查票时优先于城市默认站
        date      : 出发日期 "YYYY-MM-DD"
        source    : TrainQuerySource（预留，当前未使用）

    返回：
        [
          {
            "type": "direct" | "transfer",
            "transfers": ["中转站名", ...],
            "legs": [
              {
                "from": str, "to": str,
                "trains": [train_dict, ...]
              },
              ...
            ]
          },
          ...
        ]
    """
    from_station, from_code = _station_of(from_station or from_city)
    to_station, to_code = _station_of(to_station or to_city)

    routes: List[Dict[str, Any]] = []

    # ── 直达路线 ──
    try:
        from agenda.train_query import query_trains
        result = query_trains(
            from_station=from_code or from_station or from_city,
            to_station=to_code or to_station or to_city,
            start_date=date,
            end_date=date,
        )
        direct_trains: List[Dict[str, Any]] = []
        for day in result.get("days", []):
            for t in day.get("trains", []):
                direct_trains.append({
                    "train_no": t.get("train_no", ""),
                    "depart": t.get("depart_time", ""),
                    "arrive": t.get("arrive_time", ""),
                    "duration": t.get("duration", ""),
                    "seats": t.get("seats", {}),
                    "deeplink": t.get("deeplink", ""),
                    "available": t.get("available", True),
                })
        if direct_trains:
            routes.append({
                "type": "direct",
                "transfers": [],
                "legs": [{
                    "from": from_station,
                    "to": to_station,
                    "trains": direct_trains,
                }],
            })
    except Exception:
        # 查询失败 → 直达为空，继续尝试中转
        pass

    # ── 中转路线（常见枢纽：武汉/郑州/南京/长沙/济南）──
    # 仅在直达为空或直达车次很少时尝试
    if len(routes) == 0 or (routes[0]["legs"] and len(routes[0]["legs"][0].get("trains", [])) < 2):
        hubs = ["武汉", "郑州", "南京", "长沙", "济南", "合肥", "杭州"]
        for hub in hubs:
            if hub in (from_city, to_city):
                continue
            try:
                from agenda.train_query import query_trains as qt
                leg1 = qt(from_station=from_code or from_station or from_city, to_station=hub,
                          start_date=date, end_date=date)
                leg1_trains: List[Dict[str, Any]] = []
                for day in leg1.get("days", []):
                    for t in day.get("trains", []):
                        if t.get("available"):
                            leg1_trains.append({
                                "train_no": t.get("train_no", ""),
                                "depart": t.get("depart_time", ""),
                                "arrive": t.get("arrive_time", ""),
                                "duration": t.get("duration", ""),
                                "seats": t.get("seats", {}),
                                "deeplink": t.get("deeplink", ""),
                            })
                if not leg1_trains:
                    continue

                leg2 = qt(from_station=hub, to_station=to_code or to_station or to_city,
                          start_date=date, end_date=date)
                leg2_trains: List[Dict[str, Any]] = []
                for day in leg2.get("days", []):
                    for t in day.get("trains", []):
                        if t.get("available"):
                            leg2_trains.append({
                                "train_no": t.get("train_no", ""),
                                "depart": t.get("depart_time", ""),
                                "arrive": t.get("arrive_time", ""),
                                "duration": t.get("duration", ""),
                                "seats": t.get("seats", {}),
                                "deeplink": t.get("deeplink", ""),
                            })
                if not leg2_trains:
                    continue

                hub_station = _station_of(hub)
                routes.append({
                    "type": "transfer",
                    "transfers": [hub],
                    "legs": [
                        {
                            "from": from_station,
                            "to": hub_station[0],
                            "trains": leg1_trains[:5],  # 每段最多5趟
                        },
                        {
                            "from": hub_station[0],
                            "to": to_station,
                            "trains": leg2_trains[:5],
                        },
                    ],
                })
                break  # 找到一个可用的中转站即停止
            except Exception:
                continue

    # ── 完全无结果时返回降级提示 ──
    if not routes:
        routes.append({
            "type": "direct",
            "transfers": [],
            "legs": [{
                "from": from_station,
                "to": to_station,
                "trains": [{
                    "train_no": "请在12306查询",
                    "depart": "--:--",
                    "arrive": "--:--",
                    "duration": "--",
                    "seats": {},
                    "deeplink": leftticket_url(from_station, from_code,
                                                to_station, to_code, date),
                    "available": True,
                }],
            }],
        })

    return routes


def build_booking_plan(events: List[Dict[str, Any]], home_city: str,
                       *, transit_buffer: int = TRANSIT_BUFFER_MIN) -> Dict[str, Any]:
    home_station = _city_link_station(home_city)
    trips = detect_trips(events, home_city)

    plan: List[Dict[str, Any]] = []
    for city, evs in trips.items():
        evs_sorted = sorted(evs, key=lambda e: (e["event_date"], e["event_time"]))
        first, last = evs_sorted[0], evs_sorted[-1]
        dest_station = _city_link_station(city)

        # 去程：必须在 first 事件前 buffer 分钟抵达目的站
        arrive_by = _dt(first["event_date"], first["event_time"]) - timedelta(minutes=transit_buffer)
        out_date = arrive_by.strftime("%Y-%m-%d")
        outbound = {
            "from_city": home_city, "from_station": home_station[0], "from_code": home_station[1],
            "to_city": city, "to_station": dest_station[0], "to_code": dest_station[1],
            "arrive_by": arrive_by.strftime(_DT),
            "suggest_depart_date": out_date,
            "anchor_event": {"title": first["title"],
                             "datetime": f'{first["event_date"]} {first["event_time"]}'},
            "deeplink": leftticket_url(home_station[0], home_station[1],
                                       dest_station[0], dest_station[1], out_date),
            "manual_hint": (f'在 12306 搜索 {home_station[0]} → {dest_station[0]}，'
                            f'乘车日期 {out_date}，选 {arrive_by.strftime("%H:%M")} 前到达的车次'),
            "candidate_trains": [],   # 默认不填；接入合规时刻源后可补
        }

        # 返程：last 事件后 buffer 分钟再出发（无时长字段，保守以起点 + buffer 估"最早返程"）
        depart_after = _dt(last["event_date"], last["event_time"]) + timedelta(minutes=transit_buffer)
        ret_date = depart_after.strftime("%Y-%m-%d")
        ret = {
            "from_city": city, "from_station": dest_station[0], "from_code": dest_station[1],
            "to_city": home_city, "to_station": home_station[0], "to_code": home_station[1],
            "depart_after": depart_after.strftime(_DT),
            "suggest_depart_date": ret_date,
            "anchor_event": {"title": last["title"],
                             "datetime": f'{last["event_date"]} {last["event_time"]}'},
            "deeplink": leftticket_url(dest_station[0], dest_station[1],
                                       home_station[0], home_station[1], ret_date),
            "manual_hint": (f'在 12306 搜索 {dest_station[0]} → {home_station[0]}，'
                            f'乘车日期 {ret_date}，选 {depart_after.strftime("%H:%M")} 之后出发的车次'),
            "candidate_trains": [],
        }

        plan.append({
            "destination": city,
            "related_events": [{"title": e["title"], "date": e["event_date"], "time": e["event_time"]}
                               for e in evs_sorted],
            "outbound": outbound,
            "return": ret,
            "notes": "时刻为约束建议（事件无时长字段）；实际车次请在 12306 按约束自行挑选。",
        })

    return {
        "home_city": home_city,
        "transit_buffer_min": transit_buffer,
        "trips": plan,
        "disclaimer": (
            "本计划仅做出行规划与官方跳转，不代订票、不抓取余票、不保存任何账号信息。"
            "实际购票需在 12306 官方渠道完成实名登录、验证码与支付。"
            "车站电报码与跳转链接以 12306 现行页面为准，链接旁附手动检索说明作兜底。"
        ),
    }

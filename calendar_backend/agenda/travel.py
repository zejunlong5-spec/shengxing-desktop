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
from typing import List, Dict, Any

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
    "南京站": ("南京", "NJN"),
    "南京南站": ("南京南", "NKH"),
    "北京西站": ("北京西", "BXP"),
    "北京站": ("北京", "BJP"),
    "上海站": ("上海", "SHH"),
    "广州站": ("广州", "GZQ"),
    "杭州站": ("杭州", "HZH"),
    "苏州站": ("苏州", "SUH"),
}
CITY_NAMES = list(STATION_MAP.keys())

TRANSIT_BUFFER_MIN = 60   # 到站 → 会场缓冲（默认 1 小时）
_DT = "%Y-%m-%d %H:%M"


def _dt(d: str, t: str) -> datetime:
    return datetime.strptime(f"{d} {t}", _DT)


def detect_trips(events: List[Dict[str, Any]], home_city: str) -> Dict[str, List[Dict[str, Any]]]:
    """
    扫描事件的 标题 + 描述 + 分类，命中"非 home_city 的已知城市"即归入该城市行程。
    一个事件只归一个城市（命中即 break），避免重复。
    """
    trips: Dict[str, List[Dict[str, Any]]] = {}
    for e in events:
        text = f"{e.get('title', '')} {e.get('description', '')} {e.get('category', '')}"
        for city in CITY_NAMES:
            if city == home_city:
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
    fs = quote(f"{from_name},{from_code}")
    ts = quote(f"{to_name},{to_code}")
    return ("https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
            f"&fs={fs}&ts={ts}&date={date}&flag=N,N,Y")


def _station_of(city: str) -> tuple:
    """返回 (站名, 电报码)；优先内置默认站，其次查 DB，未知城市返回占位。"""
    # 1) 内置默认（STATION_MAP 中的主要站，保证向后兼容）
    if city in STATION_MAP:
        return STATION_MAP[city]

    # 2) 查数据库（覆盖更多城市 + 具体站名）
    try:
        from crud import get_station_by_name, get_stations_by_city
        # 精确匹配站名（含 "XX站" 后缀）
        for n in (city, city + "站", city + "南站", city + "北站"):
            row = get_station_by_name(n)
            if row and row.get("station_code"):
                return (row["station_name"], row["station_code"])
        # 按城市取优先级最高的火车站
        rows = get_stations_by_city(city, station_type="train")
        if rows:
            r = rows[0]
            return (r["station_name"], r["station_code"])
    except Exception:
        pass

    return (f"{city}（请在 12306 选择车站）", "")


def build_booking_plan(events: List[Dict[str, Any]], home_city: str,
                       *, transit_buffer: int = TRANSIT_BUFFER_MIN) -> Dict[str, Any]:
    home_station = _station_of(home_city)
    trips = detect_trips(events, home_city)

    plan: List[Dict[str, Any]] = []
    for city, evs in trips.items():
        evs_sorted = sorted(evs, key=lambda e: (e["event_date"], e["event_time"]))
        first, last = evs_sorted[0], evs_sorted[-1]
        dest_station = _station_of(city)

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

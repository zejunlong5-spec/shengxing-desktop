"""agent/map_tools.py —— 地图能力：POI 搜索、逆地理编码、导航跳转。

数据源策略（真实数据，不编造）：
- 优先高德 Web 服务 API（AMAP_KEY，免费 5000 次/天，中国数据质量最好）。
- 未配置 key 时降级到 OpenStreetMap Nominatim（免 key，中国 POI 覆盖较弱但可用）。
- 导航/看地图用高德 deeplink（uri.amap.com，无需 key，打开浏览器或高德 App，
  语音导航交给高德——盲人最需要的"听着走"由高德原生导航保证）。

坐标：浏览器/GPS 与 Nominatim 为 WGS84；高德 API 为 GCJ02。
  构造 deeplink 时对高德来源标 coordinate=gaode，对 WGS84 来源标 wgs84（高德自动转换）。
"""
import json
import time
import urllib.parse
import urllib.request
from typing import Dict, Any, List, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("agent.map")

try:
    from config import AMAP_KEY
except Exception:
    AMAP_KEY = ""

_UA = "voice-calendar/1.0 (demo)"
_TIMEOUT = 12


def _get_json(url: str) -> Optional[Any]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8-sig", "ignore"))
    except Exception as e:
        logger.warning(f"map 请求失败 {url[:90]}: {e}")
        return None


# ── 地理编码：地名 → 经纬度 ────────────────────────────────────────
def geocode(name: str, city: str = "") -> Optional[Dict[str, Any]]:
    """返回 {lat, lon, name, address, source}，失败 None。"""
    name = (name or "").strip()
    if not name:
        return None
    if AMAP_KEY:
        q = urllib.parse.quote(name)
        url = f"https://restapi.amap.com/v3/geocode/geo?address={q}&key={AMAP_KEY}"
        if city:
            url += f"&city={urllib.parse.quote(city)}"
        d = _get_json(url)
        if d and d.get("status") == "1" and d.get("geocodes"):
            g = d["geocodes"][0]
            loc = g.get("location", "")
            if loc and "," in loc:
                lon, lat = loc.split(",")
                return {"lat": float(lat), "lon": float(lon),
                        "name": g.get("formatted_address") or name,
                        "address": g.get("formatted_address") or "",
                        "source": "amap"}
    q = urllib.parse.quote(f"{city} {name}".strip())
    url = (f"https://nominatim.openstreetmap.org/search?format=json"
           f"&q={q}&limit=1&accept-language=zh-CN")
    d = _get_json(url)
    if isinstance(d, list) and d:
        it = d[0]
        return {"lat": float(it["lat"]), "lon": float(it["lon"]),
                "name": (it.get("display_name") or name)[:80],
                "address": it.get("display_name") or "",
                "source": "nominatim"}
    return None


# ── 逆地理编码：经纬度 → 地址 ──────────────────────────────────────
def reverse_geocode(lat: float, lon: float) -> Optional[str]:
    if AMAP_KEY:
        url = (f"https://restapi.amap.com/v3/geocode/regeo?location={lon},{lat}"
               f"&key={AMAP_KEY}")
        d = _get_json(url)
        if d and d.get("status") == "1":
            addr = d.get("regeocode", {}).get("formatted_address")
            if addr:
                return addr
    url = (f"https://nominatim.openstreetmap.org/reverse?format=json"
           f"&lat={lat}&lon={lon}&accept-language=zh-CN&zoom=18")
    d = _get_json(url)
    if isinstance(d, dict):
        return d.get("display_name")
    return None


# ── 取当前城市（用于地名消歧，如「东湖」默认优先在当前城市搜）────────
def get_city(lat: float, lon: float) -> str:
    if AMAP_KEY:
        url = (f"https://restapi.amap.com/v3/geocode/regeo?location={lon},{lat}"
               f"&key={AMAP_KEY}&extensions=base")
        # 偶发网络抖动会超时返回空；重试一次。调用方（_navigate_to/_set_location）拿到后会缓存到 session，后续不再走这里
        for attempt in range(2):
            d = _get_json(url)
            if d and d.get("status") == "1":
                comp = d.get("regeocode", {}).get("addressComponent", {})
                city = comp.get("city")
                # 直辖市/省直辖县级市的 city 可能为空或为 "[]"，回退到 province
                if not city or city == "[]":
                    city = comp.get("province") or ""
                if city:
                    return city
            if attempt == 0:
                time.sleep(0.6)
    return ""


# ── 导航 / 看地图 deeplink（无需 key）──────────────────────────────
def navigation_url(dest_lat: float, dest_lon: float, dest_name: str = "目的地",
                   from_lat: Optional[float] = None, from_lon: Optional[float] = None,
                   coord: str = "wgs84", mode: str = "car",
                   from_name: str = "我的位置", from_coord: Optional[str] = None) -> str:
    to = f"{dest_lon},{dest_lat},{urllib.parse.quote(dest_name or '目的地')}"
    travel_mode = {"driving": "car", "drive": "car", "步行": "walk",
                   "walking": "walk", "公交": "bus", "transit": "bus",
                   "骑行": "ride", "riding": "ride"}.get(mode, mode or "car")
    if travel_mode not in ("car", "walk", "bus", "ride"):
        travel_mode = "car"
    url = (f"https://uri.amap.com/navigation?to={to}&mode={travel_mode}"
           f"&coordinate={coord}&callnative=1&src=voice-calendar")
    if from_lat is not None and from_lon is not None:
        url += f"&from={from_lon},{from_lat},{urllib.parse.quote(from_name or '我的位置')}"
        if from_coord in ("gaode", "wgs84"):
            url += f"&from_coordinate={from_coord}"
    return url


def map_marker_url(lat: float, lon: float, name: str = "目的地",
                   coord: str = "wgs84") -> str:
    return (f"https://uri.amap.com/marker?position={lon},{lat}"
            f"&name={urllib.parse.quote(name or '目的地')}"
            f"&coordinate={coord}&src=voice-calendar")


def search_map_url(keyword: str, city: str = "") -> str:
    """高德地图搜索结果页：让用户在地图上看关键词的分布（附近 POI 等）。

    单个 POI 的导航用 navigation_url；批量结果统一开这个聚合搜索页，
    避免一次弹一堆导航把用户淹没。uri.amap.com 域名已在前端开链白名单。
    """
    kw = urllib.parse.quote((keyword or "").strip() or "附近")
    url = f"https://uri.amap.com/search?keyword={kw}&src=voice-calendar"
    if city:
        url += f"&city={urllib.parse.quote(city)}"
    return url


# ── 驾车路线规划：距离 / 预计耗时（供小伴朗读关键数据，需 AMAP_KEY）──
def driving_route(from_lat: float, from_lon: float,
                  to_lat: float, to_lon: float) -> Optional[Dict[str, Any]]:
    """返回 {distance_m, duration_s, tactic}；无 key 或失败返回 None。

    高德 REST direction/driving，origin/destination 均为 经度,纬度。
    只取第一条推荐路线的距离与耗时，够小伴报「还有X公里、大约Y分钟」。
    """
    if not AMAP_KEY:
        return None
    try:
        url = (f"https://restapi.amap.com/v3/direction/driving?key={AMAP_KEY}"
               f"&origin={from_lon},{from_lat}&destination={to_lon},{to_lat}"
               f"&extensions=base&strategy=0")
        d = _get_json(url)
        if d and d.get("status") == "1":
            paths = d.get("route", {}).get("paths", []) or []
            if paths:
                p = paths[0]
                return {
                    "distance_m": int(p.get("distance") or 0),
                    "duration_s": int(p.get("duration") or 0),
                    "tactic": p.get("strategy"),
                }
    except Exception as e:
        logger.warning(f"driving_route 失败: {e}")
    return None


# ── 公交换乘规划：视障/老年用户最常用的出行方式（需 AMAP_KEY）──────────
def transit_route(from_lat: float, from_lon: float, to_lat: float, to_lon: float,
                  city: str = "", city_d: str = "") -> Optional[Dict[str, Any]]:
    """公交换乘规划。返回首个方案的 {duration_min, cost, walk_m, steps, plan_count}。

    高德 REST direction/transit/integrated，origin/destination 均为 经度,纬度。
    只取第一条推荐方案——播报场景下给用户一个能照做的走法就够，方案多反而听不清。
    无 key / 失败 / 无方案 → None。
    """
    if not AMAP_KEY:
        return None
    try:
        qs = urllib.parse.urlencode({
            "key": AMAP_KEY,
            "origin": f"{from_lon},{from_lat}",
            "destination": f"{to_lon},{to_lat}",
            "city": city or city_d,
            "cityd": city_d or city,
        })
        d = _get_json(f"https://restapi.amap.com/v3/direction/transit/integrated?{qs}")
        if not (d and d.get("status") == "1"):
            return None
        transits = (d.get("route") or {}).get("transits") or []
        if not transits:
            return None
        t = transits[0]
        steps: List[Dict[str, Any]] = []
        for seg in (t.get("segments") or []):
            buslines = (seg.get("bus") or {}).get("buslines") or []
            if buslines:
                b = buslines[0]
                steps.append({
                    "type": "bus",
                    "line": b.get("name") or "",
                    "from": (b.get("departure_stop") or {}).get("name") or "",
                    "to": (b.get("arrival_stop") or {}).get("name") or "",
                    "stops": int(b.get("via_num") or 0),
                })
            walking = seg.get("walking") or {}
            if walking.get("distance"):
                steps.append({"type": "walk", "distance_m": int(walking.get("distance") or 0)})
            railway = seg.get("railway") or {}
            if railway.get("name"):
                steps.append({"type": "rail", "name": railway.get("name")})
        return {
            "duration_min": int(int(t.get("duration") or 0) // 60),
            "cost": float(t.get("cost") or 0),
            "walk_m": int(t.get("walking_distance") or 0),
            "steps": steps,
            "plan_count": len(transits),
            "source": "amap",
        }
    except Exception as e:
        logger.warning(f"transit_route 失败: {e}")
        return None


def describe_transit(r: Optional[Dict[str, Any]]) -> str:
    """把乘换方案说成人话。纯函数，可脱离网络单测。"""
    if not r:
        return ""
    parts = []
    dur = r.get("duration_min")
    if dur is not None:
        parts.append(f"大约 {dur} 分钟")
    if r.get("walk_m"):
        parts.append(f"全程步行约 {r['walk_m']} 米")
    if r.get("cost"):
        parts.append(f"票价约 {r['cost']:.0f} 元")
    head = "坐公交地铁" + "，".join(parts) if parts else "坐公交地铁"
    detail = []
    for s in r.get("steps") or []:
        if s.get("type") == "bus" and s.get("line"):
            seg = f"乘{s['line']}"
            if s.get("from"):
                seg += f"，在{s['from']}上车"
            if s.get("to"):
                seg += f"，到{s['to']}下车"
            if s.get("stops"):
                seg += f"，共{s['stops']}站"
            detail.append(seg)
        elif s.get("type") == "walk" and s.get("distance_m"):
            detail.append(f"步行约 {s['distance_m']} 米")
        elif s.get("type") == "rail" and s.get("name"):
            detail.append(f"乘{s['name']}")
    if detail:
        return head + "：" + "；".join(detail)
    return head


# ── POI 搜索 ──────────────────────────────────────────────────────
def bearing_word(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """两点间的地理方位词（8 方位）。桌面端没有指南针，"我的朝向"不可知，
    所以只能给地理方位（如"东北方向"），不能假装是"正前方"。"""
    try:
        import math
        dlon = math.radians(lon2 - lon1)
        rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
        y = math.sin(dlon) * math.cos(rlat2)
        x = (math.cos(rlat1) * math.sin(rlat2)
             - math.sin(rlat1) * math.cos(rlat2) * math.cos(dlon))
        brg = (math.degrees(math.atan2(y, x)) + 360) % 360
        words = ["正北", "东北", "正东", "东南", "正南", "西南", "正西", "西北"]
        return words[int((brg + 22.5) % 360 // 45)]
    except Exception:
        return ""


def distance_text(meters: Any) -> str:
    """米数 → 口语距离。高德返回字符串米数，OSM 无此字段。"""
    try:
        m = float(str(meters).replace("米", "").strip())
    except Exception:
        return ""
    if m < 0:
        return ""
    if m < 1000:
        return f"约 {int(m)} 米"
    return f"约 {m / 1000:.1f} 公里"


def search_poi(keyword: str, city: str = "",
               lat: Optional[float] = None, lon: Optional[float] = None,
               limit: int = 10) -> Dict[str, Any]:
    keyword = (keyword or "").strip()
    if not keyword:
        return {"ok": False, "msg": "搜索关键词不能为空", "pois": [], "source": "none"}
    pois: List[Dict[str, Any]] = []
    source = "none"
    if AMAP_KEY:
        source = "amap"
        if lat is not None and lon is not None:
            url = (f"https://restapi.amap.com/v3/place/around?key={AMAP_KEY}"
                   f"&location={lon},{lat}&keywords={urllib.parse.quote(keyword)}"
                   f"&radius=3000&offset={limit}&page=1&extensions=base")
        else:
            url = (f"https://restapi.amap.com/v3/place/text?key={AMAP_KEY}"
                   f"&keywords={urllib.parse.quote(keyword)}"
                   f"&city={urllib.parse.quote(city) if city else ''}"
                   f"&offset={limit}&page=1&extensions=base")
        d = _get_json(url)
        if d and d.get("status") == "1":
            for p in d.get("pois", []) or []:
                loc = p.get("location", "")
                plat = plon = None
                if loc and "," in loc:
                    plon, plat = loc.split(",")
                pois.append({
                    "name": p.get("name"),
                    "address": p.get("address") or (
                        (p.get("pname") or "") + (p.get("cityname") or "") + (p.get("adname") or "")),
                    "lat": float(plat) if plat else None,
                    "lon": float(plon) if plon else None,
                    "distance": p.get("distance"),
                    "tel": p.get("tel"),
                    "source": "amap",
                })
    if not pois:
        source = "nominatim"
        q = keyword
        if city:
            q = f"{city} {q}"
        if lat is not None and lon is not None:
            q = f"{keyword} near {lat},{lon}"
        url = (f"https://nominatim.openstreetmap.org/search?format=json"
               f"&q={urllib.parse.quote(q)}&limit={limit}&accept-language=zh-CN")
        d = _get_json(url)
        if isinstance(d, list):
            for it in d:
                pois.append({
                    "name": (it.get("display_name") or "")[:50],
                    "address": it.get("display_name") or "",
                    "lat": float(it["lat"]) if it.get("lat") else None,
                    "lon": float(it["lon"]) if it.get("lon") else None,
                    "distance": None,
                    "tel": None,
                    "source": "nominatim",
                })
    for p in pois:
        if p.get("lat") is not None and p.get("lon") is not None:
            coord = "gaode" if p.get("source") == "amap" else "wgs84"
            p["nav_url"] = navigation_url(p["lat"], p["lon"], p.get("name", "目的地"),
                                          coord=coord)
            p["map_url"] = map_marker_url(p["lat"], p["lon"], p.get("name", "目的地"),
                                          coord=coord)
            if lat is not None and lon is not None:
                p["bearing"] = bearing_word(lat, lon, p["lat"], p["lon"])
            p["distance_text"] = distance_text(p.get("distance"))
    return {"ok": bool(pois), "msg": f"找到 {len(pois)} 个结果",
            "pois": pois, "source": source}

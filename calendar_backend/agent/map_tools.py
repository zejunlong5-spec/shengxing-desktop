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


# ── POI 搜索 ──────────────────────────────────────────────────────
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
    return {"ok": bool(pois), "msg": f"找到 {len(pois)} 个结果",
            "pois": pois, "source": source}

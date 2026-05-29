"""
天气初步规划（Day5）。

边界 / 设计：
- 数据源选 Open-Meteo：免 API key、无反爬、直接返回 JSON、含中国城市经纬度，
  与 travel.py / train_query.py 的"容错 + best-effort + 兜底"哲学一致
  （不爬中国天气网 / 和风，避免 key 管理与 HTML 解析）。
- 任何网络异常 / 城市不在表 → 返回 None，绝不抛错（局部失败、整体可用）。
- planning_hints / collect_weather 的建议生成是纯函数，可脱离网络单测。
"""

import concurrent.futures
import json
import urllib.request
from typing import Optional, Dict, Any, List

# 城市 → 经纬度。可与 travel.STATION_MAP 的城市集合对齐；这里按需内置常用城市。
CITY_GEO: Dict[str, tuple] = {
    "北京": (39.90, 116.40), "上海": (31.23, 121.47), "广州": (23.13, 113.26),
    "深圳": (22.54, 114.06), "杭州": (30.27, 120.16), "南京": (32.06, 118.80),
    "苏州": (31.30, 120.62), "成都": (30.57, 104.07), "重庆": (29.56, 106.55),
    "武汉": (30.59, 114.31), "长沙": (28.23, 112.94), "西安": (34.34, 108.94),
    "天津": (39.13, 117.20), "郑州": (34.75, 113.62), "济南": (36.65, 117.12),
    "青岛": (36.07, 120.38), "合肥": (31.82, 117.23), "厦门": (24.48, 118.09),
    "福州": (26.07, 119.30), "南昌": (28.68, 115.86),
}

# WMO weather code → 中文（节选；查不到的码归为"未知"）
_WMO = {0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
        51: "小毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 71: "小雪",
        73: "中雪", 75: "大雪", 80: "阵雨", 95: "雷阵雨"}


def fetch_weather(city: str, date: str, *, timeout: int = 8) -> Optional[Dict[str, Any]]:
    """取某城某天天气。失败 / 未知城市 → None（不抛错）。date: 'YYYY-MM-DD'。"""
    if city not in CITY_GEO:
        return None
    lat, lon = CITY_GEO[city]
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        f"&timezone=Asia%2FShanghai&start_date={date}&end_date={date}"
    )
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            d = json.load(r).get("daily", {})
        if not d.get("time"):
            return None
        code = (d.get("weather_code") or [None])[0]
        return {
            "city": city,
            "date": date,
            "high": (d.get("temperature_2m_max") or [None])[0],
            "low": (d.get("temperature_2m_min") or [None])[0],
            "precip_prob": (d.get("precipitation_probability_max") or [None])[0],
            "condition": _WMO.get(code, "未知"),
        }
    except Exception:
        return None   # 兜底：天气拿不到不影响其余段


def planning_hints(w: Optional[Dict[str, Any]]) -> List[str]:
    """
    把单条【出发地】天气翻成出发视角的可执行建议（纯函数，可单测）。
    语义是"从这儿出发那天的通勤/赶车条件"，不是目的地体验。
    """
    if not w:
        return []
    tips: List[str] = []
    pp, low, high = w.get("precip_prob"), w.get("low"), w.get("high")
    if isinstance(pp, (int, float)) and pp >= 50:
        tips.append(f'出发地 {w["city"]} {w["date"]} 降水概率 {int(pp)}%，带伞并预留赶车时间（雨天易堵、易误车）')
    if isinstance(low, (int, float)) and low <= 5:
        tips.append(f'出发地 {w["city"]} {w["date"]} 气温较低（最低 {round(low)}℃），注意保暖、早点出门')
    if isinstance(high, (int, float)) and high >= 32:
        tips.append(f'出发地 {w["city"]} {w["date"]} 高温（最高 {round(high)}℃），注意防暑补水')
    return tips


def collect_weather(city_dates: List[tuple], max_workers: int = 4) -> Dict[str, Any]:
    """
    city_dates: [(city, 'YYYY-MM-DD'), ...]，Day5 只传出发地 home_city × 选择区间每天。
    返回 { by_city: {city: weather|None}, hints: [...], source, method }

    使用 ThreadPoolExecutor 并发拉取多天天气，N 天从 N×串行缩短为 ~1×并发。
    """
    by_city: Dict[str, Optional[Dict[str, Any]]] = {}
    hints: List[str] = []
    any_live = False

    workers = min(max_workers, len(city_dates)) if city_dates else 1
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(fetch_weather, c, d): (c, d) for c, d in city_dates}
        for fut in concurrent.futures.as_completed(futures):
            city, date = futures[fut]
            try:
                w = fut.result(timeout=10)
            except Exception:
                w = None
            by_city[city] = w
            if w:
                any_live = True
                hints.extend(planning_hints(w))

    return {
        "by_city": by_city,
        "hints": hints,
        "source": "open-meteo",
        "method": "live" if any_live else "unavailable",
    }


# ── 以下两个纯函数供 §十一 智能筛选使用（天气分 + 极端判定），同样作用于【出发地】天气 ──

# 天气状况分档（晴 > 多云 > 阴 > 雨 > 雪）。键对齐 _WMO 的中文输出。
_CONDITION_SCORE = {
    "晴": 100, "晴间多云": 90, "多云": 80, "阴": 65, "雾": 55, "雾凇": 50,
    "小毛雨": 45, "小雨": 40, "阵雨": 38, "中雨": 30, "大雨": 20, "雷阵雨": 18,
    "小雪": 35, "中雪": 25, "大雪": 12, "未知": 60,
}
_EXTREME_CONDITIONS = {"大雨", "雷阵雨", "大雪"}
_EXTREME_PRECIP = 80   # 降水概率 ≥ 此值也视为极端


def weather_score(w: Optional[Dict[str, Any]]) -> int:
    """出发地单日天气 → 0–100（越高越宜出发）。拿不到→中性 60。降水概率做小幅微调。"""
    if not w:
        return 60
    base = _CONDITION_SCORE.get(w.get("condition", "未知"), 60)
    pp = w.get("precip_prob")
    if isinstance(pp, (int, float)):
        base -= min(20, pp * 0.2)
    return max(0, round(base))


def is_extreme(w: Optional[Dict[str, Any]]) -> bool:
    """出发地是否极端天气（暴雨/暴雪/降水≥80%）。拿不到→False。"""
    if not w:
        return False
    if w.get("condition") in _EXTREME_CONDITIONS:
        return True
    pp = w.get("precip_prob")
    return isinstance(pp, (int, float)) and pp >= _EXTREME_PRECIP

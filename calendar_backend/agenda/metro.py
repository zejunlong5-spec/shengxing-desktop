"""
地铁出行规划（Day4 增强）。

功能：
  - 地铁站名模糊查找
  - 跨站最优路线计算（直达 / 换乘）
  - 行程时间估算（含换乘步行时间）
  - 与日历事件冲突检测
  - 多城市支持（北京/上海/广州/深圳）

数据结构：
  每条线路: {name, stations: [站名列表], transfer_stations: {站名: [可换乘线路]}}
  每个城市: {lines: [...], station_index: {站名: [(线路名, 索引)]}}

纯函数设计，可脱离数据库/LLM 单测。
"""

from typing import Optional, List, Dict, Any, Tuple
from collections import defaultdict

# ════════════════════════════════════════════════════════════════════
# 地铁数据（北京/上海/广州/深圳 主要线路）
# ════════════════════════════════════════════════════════════════════

_METRO_DATA: Dict[str, dict] = {
    "北京": {
        "lines": [
            {
                "name": "1号线", "color": "#c23a30",
                "stations": ["苹果园", "古城", "八角游乐园", "八宝山", "玉泉路", "五棵松", "万寿路",
                             "公主坟", "军事博物馆", "木樨地", "南礼士路", "复兴门", "西单", "天安门西",
                             "天安门东", "王府井", "东单", "建国门", "永安里", "国贸", "大望路",
                             "四惠", "四惠东"],
                "transfers": {"复兴门": ["2号线"], "建国门": ["2号线"], "东单": ["5号线"],
                             "国贸": ["10号线"], "大望路": ["14号线"], "四惠": ["八通线"],
                             "军事博物馆": ["9号线"], "西单": ["4号线"], "王府井": ["8号线"]},
            },
            {
                "name": "2号线", "color": "#004b87",
                "stations": ["西直门", "积水潭", "鼓楼大街", "安定门", "雍和宫", "东直门", "东四十条",
                             "朝阳门", "建国门", "北京站", "崇文门", "前门", "和平门", "宣武门",
                             "长椿街", "复兴门", "阜成门", "车公庄"],
                "transfers": {"西直门": ["4号线","13号线"], "雍和宫": ["5号线"], "东直门": ["13号线"],
                             "朝阳门": ["6号线"], "建国门": ["1号线"], "崇文门": ["5号线"],
                             "宣武门": ["4号线"], "复兴门": ["1号线"], "车公庄": ["6号线"],
                             "鼓楼大街": ["8号线"]},
            },
            {
                "name": "4号线", "color": "#008c95",
                "stations": ["安河桥北", "北宫门", "西苑", "圆明园", "北京大学东门", "中关村",
                             "海淀黄庄", "人民大学", "魏公村", "国家图书馆", "动物园", "西直门",
                             "新街口", "平安里", "西四", "灵境胡同", "西单", "宣武门", "菜市口",
                             "陶然亭", "北京南站", "马家堡", "角门西", "公益西桥", "新宫", "西红门"],
                "transfers": {"西直门": ["2号线","13号线"], "西单": ["1号线"], "宣武门": ["2号线"],
                             "海淀黄庄": ["10号线"], "国家图书馆": ["9号线"], "角门西": ["10号线"],
                             "北京南站": ["14号线"], "平安里": ["6号线"], "菜市口": ["7号线"]},
            },
            {
                "name": "5号线", "color": "#a6217f",
                "stations": ["天通苑北", "天通苑", "天通苑南", "立水桥", "立水桥南", "北苑路北",
                             "大屯路东", "惠新西街北口", "惠新西街南口", "和平西桥", "和平里北街",
                             "雍和宫", "北新桥", "张自忠路", "东四", "灯市口", "东单", "崇文门",
                             "磁器口", "天坛东门", "蒲黄榆", "刘家窑", "宋家庄"],
                "transfers": {"雍和宫": ["2号线"], "东单": ["1号线"], "崇文门": ["2号线"],
                             "惠新西街南口": ["10号线"], "立水桥": ["13号线"], "东四": ["6号线"],
                             "磁器口": ["7号线"], "宋家庄": ["10号线","亦庄线"]},
            },
            {
                "name": "10号线", "color": "#0092d8",
                "stations": ["巴沟", "苏州街", "海淀黄庄", "知春里", "知春路", "西土城", "牡丹园",
                             "健德门", "北土城", "安贞门", "惠新西街南口", "芍药居", "太阳宫",
                             "三元桥", "亮马桥", "农业展览馆", "团结湖", "呼家楼", "金台夕照",
                             "国贸", "双井", "劲松", "潘家园", "十里河", "分钟寺", "成寿寺",
                             "宋家庄"],
                "transfers": {"海淀黄庄": ["4号线"], "惠新西街南口": ["5号线"], "国贸": ["1号线"],
                             "宋家庄": ["5号线","亦庄线"], "知春路": ["13号线"], "芍药居": ["13号线"],
                             "呼家楼": ["6号线"], "双井": ["7号线"], "十里河": ["14号线"]},
            },
        ],
    },
    "上海": {
        "lines": [
            {
                "name": "1号线", "color": "#e4002b",
                "stations": ["莘庄", "外环路", "莲花路", "锦江乐园", "上海南站", "漕宝路",
                             "上海体育馆", "徐家汇", "衡山路", "常熟路", "陕西南路", "黄陂南路",
                             "人民广场", "新闸路", "汉中路", "上海火车站", "中山北路", "延长路",
                             "上海马戏城", "汶水路", "彭浦新村", "共康路", "通河新村", "呼兰路",
                             "共富新村", "宝安公路", "友谊西路", "富锦路"],
                "transfers": {"上海南站": ["3号线"], "上海体育馆": ["4号线"], "徐家汇": ["9号线","11号线"],
                             "常熟路": ["7号线"], "陕西南路": ["10号线","12号线"], "人民广场": ["2号线","8号线"],
                             "汉中路": ["12号线","13号线"], "上海火车站": ["3号线","4号线"]},
            },
            {
                "name": "2号线", "color": "#82bf25",
                "stations": ["徐泾东", "虹桥火车站", "虹桥2号航站楼", "淞虹路", "北新泾", "威宁路",
                             "娄山关路", "中山公园", "江苏路", "静安寺", "南京西路", "人民广场",
                             "南京东路", "陆家嘴", "东昌路", "世纪大道", "上海科技馆", "世纪公园",
                             "龙阳路", "张江高科", "金科路", "广兰路", "唐镇", "创新中路",
                             "华夏东路", "川沙", "凌空路", "远东大道", "浦东国际机场"],
                "transfers": {"虹桥火车站": ["10号线","17号线"], "中山公园": ["3号线","4号线"],
                             "江苏路": ["11号线"], "静安寺": ["7号线"], "人民广场": ["1号线","8号线"],
                             "南京东路": ["10号线"], "世纪大道": ["4号线","6号线","9号线"],
                             "龙阳路": ["7号线","16号线","磁浮线"]},
            },
            {
                "name": "8号线", "color": "#0094d8",
                "stations": ["市光路", "嫩江路", "翔殷路", "黄兴公园", "延吉中路", "黄兴路",
                             "江浦路", "鞍山新村", "四平路", "曲阳路", "虹口足球场", "西藏北路",
                             "中兴路", "曲阜路", "人民广场", "大世界", "老西门", "陆家浜路",
                             "西藏南路", "中华艺术宫", "耀华路", "成山路", "杨思", "东方体育中心",
                             "凌兆新村", "芦恒路", "浦江镇", "江月路", "联航路", "沈杜公路"],
                "transfers": {"四平路": ["10号线"], "虹口足球场": ["3号线"], "曲阜路": ["12号线"],
                             "人民广场": ["1号线","2号线"], "老西门": ["10号线"], "陆家浜路": ["9号线"],
                             "西藏南路": ["4号线"], "耀华路": ["7号线"], "东方体育中心": ["6号线","11号线"]},
            },
        ],
    },
    "广州": {
        "lines": [
            {
                "name": "1号线", "color": "#f3ce14",
                "stations": ["西朗", "坑口", "花地湾", "芳村", "黄沙", "长寿路", "陈家祠",
                             "西门口", "公园前", "农讲所", "烈士陵园", "东山口", "杨箕",
                             "体育西路", "体育中心", "广州东站"],
                "transfers": {"黄沙": ["6号线"], "陈家祠": ["8号线"], "公园前": ["2号线"],
                             "东山口": ["6号线"], "杨箕": ["5号线"], "体育西路": ["3号线"],
                             "广州东站": ["3号线"]},
            },
            {
                "name": "2号线", "color": "#00629b",
                "stations": ["广州南站", "石壁", "会江", "南浦", "洛溪", "南洲", "东晓南",
                             "江泰路", "昌岗", "江南西", "市二宫", "海珠广场", "公园前",
                             "纪念堂", "越秀公园", "广州火车站", "三元里", "飞翔公园",
                             "白云公园", "白云文化广场", "萧岗", "江夏", "黄边", "嘉禾望岗"],
                "transfers": {"广州南站": ["7号线"], "昌岗": ["8号线"], "海珠广场": ["6号线"],
                             "公园前": ["1号线"], "广州火车站": ["5号线"], "嘉禾望岗": ["3号线","14号线"]},
            },
            {
                "name": "3号线", "color": "#eca154",
                "stations": ["番禺广场", "市桥", "汉溪长隆", "大石", "厦滘", "沥滘", "大塘",
                             "客村", "广州塔", "珠江新城", "体育西路", "石牌桥", "岗顶",
                             "华师", "五山", "天河客运站"],
                "transfers": {"汉溪长隆": ["7号线"], "沥滘": ["广佛线"], "客村": ["8号线"],
                             "广州塔": ["APM线"], "珠江新城": ["5号线"], "体育西路": ["1号线"],
                             "天河客运站": ["6号线"]},
            },
        ],
    },
    "深圳": {
        "lines": [
            {
                "name": "1号线(罗宝线)", "color": "#00b140",
                "stations": ["罗湖", "国贸", "老街", "大剧院", "科学馆", "华强路", "岗厦",
                             "会展中心", "购物公园", "香蜜湖", "车公庙", "竹子林", "侨城东",
                             "华侨城", "世界之窗", "白石洲", "高新园", "深大", "桃园",
                             "大新", "鲤鱼门", "前海湾", "新安", "宝安中心", "宝体",
                             "坪洲", "西乡", "固戍", "后瑞", "机场东"],
                "transfers": {"老街": ["3号线"], "大剧院": ["2号线"], "会展中心": ["4号线"],
                             "车公庙": ["7号线","9号线","11号线"], "世界之窗": ["2号线"],
                             "前海湾": ["5号线","11号线"], "宝安中心": ["5号线"]},
            },
            {
                "name": "2号线(蛇口线)", "color": "#db5a1a",
                "stations": ["赤湾", "蛇口港", "海上世界", "水湾", "东角头", "湾厦", "海月",
                             "登良", "后海", "科苑", "红树湾", "世界之窗", "侨城北", "深康",
                             "安托山", "侨香", "香蜜", "香梅北", "景田", "莲花西", "福田",
                             "市民中心", "岗厦北", "华强北", "燕南", "大剧院", "湖贝",
                             "黄贝岭", "新秀"],
                "transfers": {"后海": ["11号线"], "世界之窗": ["1号线"], "福田": ["3号线","11号线"],
                             "大剧院": ["1号线"], "黄贝岭": ["5号线"], "景田": ["9号线"],
                             "安托山": ["7号线"]},
            },
            {
                "name": "5号线(环中线)", "color": "#8e44ad",
                "stations": ["赤湾", "荔湾", "铁路公园", "妈湾", "前湾公园", "前湾", "桂湾",
                             "前海湾", "临海", "宝华", "宝安中心", "翻身", "灵芝", "洪浪北",
                             "兴东", "留仙洞", "西丽", "大学城", "塘朗", "长岭陂", "深圳北站",
                             "民治", "五和", "坂田", "杨美", "上水径", "下水径", "长龙",
                             "布吉", "百鸽笼", "布心", "太安", "怡景", "黄贝岭"],
                "transfers": {"前海湾": ["1号线","11号线"], "宝安中心": ["1号线"],
                             "深圳北站": ["4号线","6号线"], "布吉": ["3号线","14号线"],
                             "黄贝岭": ["2号线"], "西丽": ["7号线"], "太安": ["7号线"]},
            },
        ],
    },
}


# ════════════════════════════════════════════════════════════════════
# 核心函数
# ════════════════════════════════════════════════════════════════════

def get_supported_cities() -> List[str]:
    """返回支持地铁查询的城市列表。"""
    return sorted(_METRO_DATA.keys())


def get_city_lines(city: str) -> List[Dict[str, Any]]:
    """返回某城市所有地铁线路信息。"""
    data = _METRO_DATA.get(city)
    if not data:
        return []
    return [{"name": l["name"], "color": l["color"], "station_count": len(l["stations"])}
            for l in data["lines"]]


def find_station(city: str, name: str) -> List[Dict[str, Any]]:
    """
    模糊搜索地铁站（优先查 DB，回退内存字典）。

    返回: [{city, line, station, index, is_transfer, transfers: [...]}]
    """
    # 优先从数据库查
    try:
        import json
        from crud import get_stations
        rows = get_stations(station_type="metro", city=city, keyword=name)
        if rows:
            results = []
            for r in rows:
                lines = json.loads(r.get("metro_lines", "[]")) if isinstance(r.get("metro_lines"), str) else r.get("metro_lines", [])
                transfers = json.loads(r.get("transfer_to", "[]")) if isinstance(r.get("transfer_to"), str) else r.get("transfer_to", [])
                line_name = lines[0]["line"] if lines else ""
                results.append({
                    "city": r["city"],
                    "line": line_name,
                    "station": r["station_name"],
                    "index": 0,
                    "is_transfer": bool(r.get("is_transfer")),
                    "transfers": transfers,
                })
            if results:
                return results
    except Exception:
        pass  # DB 不可用时回退到字典

    # 内存字典回退
    data = _METRO_DATA.get(city)
    if not data:
        return []

    results = []
    for line in data["lines"]:
        for i, st in enumerate(line["stations"]):
            if name in st or st in name:
                transfers = line["transfers"].get(st, [])
                results.append({
                    "city": city,
                    "line": line["name"],
                    "station": st,
                    "index": i,
                    "is_transfer": len(transfers) > 0,
                    "transfers": transfers,
                })
    return results


def find_route(city: str, from_station: str, to_station: str) -> Dict[str, Any]:
    """
    计算两站之间的最优地铁线路。

    算法：
      1. 先查是否在同一条线路上（直达）
      2. 不同线路时，通过换乘站 BFS 找最短路径

    返回: {
      "city": str, "from": str, "to": str,
      "type": "direct" | "transfer" | "not_found",
      "lines": [线路名列表],
      "stations": 经过站数,
      "transfers": [{station, from_line, to_line}],
      "route": ["站A", "站B", ...],
    }
    """
    data = _METRO_DATA.get(city)
    if not data:
        return {"city": city, "from": from_station, "to": to_station,
                "type": "not_found", "hint": f"不支持的城市: {city}"}

    # 标准化站名 → 找到实际站名
    from_match = find_station(city, from_station)
    to_match = find_station(city, to_station)
    if not from_match or not to_match:
        return {"city": city, "from": from_station, "to": to_station,
                "type": "not_found", "hint": "未找到对应地铁站"}

    # 如果同名站在多条线路上，取第一条
    from_info = from_match[0]
    to_info = to_match[0]
    from_st = from_info["station"]
    to_st = to_info["station"]

    # 同站
    if from_st == to_st:
        return {"city": city, "from": from_st, "to": to_st,
                "type": "direct", "lines": [from_info["line"]],
                "stations": 0, "transfers": [], "route": [from_st]}

    # 情况1：同一条线路（直达）
    if from_info["line"] == to_info["line"]:
        line = from_info["line"]
        line_data = next(l for l in data["lines"] if l["name"] == line)
        fi = line_data["stations"].index(from_st)
        ti = line_data["stations"].index(to_st)
        step = 1 if fi < ti else -1
        route_stations = line_data["stations"][fi:ti+step:step]
        return {
            "city": city, "from": from_st, "to": to_st,
            "type": "direct", "lines": [line],
            "stations": abs(ti - fi),
            "transfers": [],
            "route": route_stations,
        }

    # 情况2：需要换乘（BFS 找最短路径）
    result = _bfs_find_route(data, from_st, to_st)
    if result:
        result["city"] = city
        return result

    return {"city": city, "from": from_st, "to": to_st,
            "type": "not_found", "hint": "未找到可达路径"}


def _bfs_find_route(data: dict, from_st: str, to_st: str) -> Optional[Dict[str, Any]]:
    """
    BFS 搜索最短换乘路径。
    状态 = (站名, 当前线路, 路径站列表, 路径线列表, 换乘列表)
    """
    from collections import deque

    # 构建线路名查找索引（handle name mismatches robustly）
    line_index: Dict[str, dict] = {l["name"]: l for l in data["lines"]}

    # 构建每个站的所有可能线路
    station_lines: Dict[str, List[str]] = defaultdict(list)
    for line in data["lines"]:
        for st in line["stations"]:
            station_lines[st].append(line["name"])

    if from_st not in station_lines or to_st not in station_lines:
        return None

    visited = set()
    queue = deque()

    for start_line in station_lines[from_st]:
        queue.append((from_st, start_line, [], [start_line], []))
        visited.add((from_st, start_line))

    while queue:
        cur_st, cur_line, path_st, path_ln, transfers = queue.popleft()

        if cur_st == to_st:
            route = _build_simple_route(line_index, from_st, to_st, path_ln, transfers)
            transfer_count = len(transfers)
            total_stations = max(0, len(route) - 1)  # route 含起点，减去起点就是站数
            return {
                "city": "", "from": from_st, "to": to_st,
                "type": "transfer" if transfer_count else "direct",
                "lines": path_ln,
                "stations": total_stations,
                "transfers": transfers,
                "route": route,
            }

        # 扩展：同线相邻站
        ld = line_index.get(cur_line)
        if ld and cur_st in ld["stations"]:
            ci = ld["stations"].index(cur_st)
            for di in [ci - 1, ci + 1]:
                if 0 <= di < len(ld["stations"]):
                    next_st = ld["stations"][di]
                    if (next_st, cur_line) not in visited:
                        visited.add((next_st, cur_line))
                        queue.append((next_st, cur_line, path_st, path_ln, transfers))

        # 扩展：同站换乘
        transfers_map = ld.get("transfers", {}) if ld else {}
        for tl in transfers_map.get(cur_st, []):
            if tl in line_index and (cur_st, tl) not in visited:
                visited.add((cur_st, tl))
                new_transfers = transfers + [{"station": cur_st, "from_line": cur_line, "to_line": tl}]
                new_path_ln = path_ln + [tl]
                queue.append((cur_st, tl, path_st, new_path_ln, new_transfers))

    return None


def _build_simple_route(line_index, from_st, to_st, path_ln, transfers):
    """Build the full station-by-station route."""
    if not path_ln:
        return [from_st]
    route = [from_st]
    checkpoints = [t["station"] for t in transfers] + [to_st]
    for i, ln in enumerate(path_ln):
        ld = line_index.get(ln)
        if not ld:
            continue
        seg_end = checkpoints[i]
        seg_start = route[-1]
        if seg_start not in ld["stations"] or seg_end not in ld["stations"]:
            continue
        si = ld["stations"].index(seg_start)
        ei = ld["stations"].index(seg_end)
        step = 1 if si < ei else -1
        for j in range(si + step, ei + step, step):
            route.append(ld["stations"][j])
    return route


def estimate_time(stations: int, transfer_count: int = 0) -> Dict[str, Any]:
    """
    估算地铁行程时间。

    参数：
      - 每站约 2.5 分钟（含停靠）
      - 每次换乘步行约 5 分钟
      - 起步时间 2 分钟（进站安检）
    """
    ride_minutes = stations * 2.5
    transfer_minutes = transfer_count * 5
    base_minutes = 2  # 进站
    total = base_minutes + ride_minutes + transfer_minutes
    return {
        "total_minutes": round(total, 1),
        "ride_minutes": round(ride_minutes, 1),
        "transfer_minutes": transfer_minutes,
        "base_minutes": base_minutes,
        "breakdown": f"进站{base_minutes}分 + 乘车{ride_minutes}分 + 换乘{transfer_minutes}分",
    }


def check_calendar_conflict(
    metro_depart_time: str,
    metro_arrive_time: str,
    date_str: str,
    events: List[Dict[str, Any]],
    buffer_minutes: int = 30,
) -> Tuple[bool, List[str]]:
    """
    检测地铁出行时间是否与日历事件冲突。

    冲突定义：事件时间落在 [地铁出发 - buffer, 地铁到达 + buffer] 范围内。
    """
    if not events:
        return False, []

    try:
        dh, dm = map(int, metro_depart_time.split(":"))
        dep_total = dh * 60 + dm
        ah, am = map(int, metro_arrive_time.split(":"))
        arr_total = ah * 60 + am
    except (ValueError, AttributeError):
        return False, []

    conflicts = []
    for ev in events:
        if ev.get("event_date") != date_str:
            continue
        try:
            eh, em = map(int, ev["event_time"].split(":"))
            ev_total = eh * 60 + em
        except (ValueError, KeyError):
            continue
        if (dep_total - buffer_minutes) <= ev_total <= (arr_total + buffer_minutes):
            conflicts.append(ev.get("title", "未知"))

    return len(conflicts) > 0, conflicts


def plan_metro_trip(
    city: str,
    from_station: str,
    to_station: str,
    depart_time: str = "09:00",
    date_str: str = "",
    events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    一键规划地铁出行。

    返回: {
      route: {...},          # find_route 结果
      time_estimate: {...},  # estimate_time 结果
      depart_time: str,
      arrive_time: str,
      has_conflict: bool,
      conflict_titles: [...],
    }
    """
    route = find_route(city, from_station, to_station)
    if route["type"] == "not_found":
        return {"success": False, **route}

    transfer_count = len(route.get("transfers", []))
    time_est = estimate_time(route["stations"], transfer_count)

    # 计算到达时间
    try:
        dh, dm = map(int, depart_time.split(":"))
        total_min = dh * 60 + dm + int(time_est["total_minutes"])
        arrive_h = (total_min // 60) % 24
        arrive_m = total_min % 60
        arrive_time = f"{arrive_h:02d}:{arrive_m:02d}"
    except (ValueError, AttributeError):
        arrive_time = ""

    # 冲突检测
    has_conflict = False
    conflict_titles = []
    if date_str and events:
        has_conflict, conflict_titles = check_calendar_conflict(
            depart_time, arrive_time, date_str, events
        )

    return {
        "success": True,
        "city": city,
        "from": route["from"],
        "to": route["to"],
        "route_type": route["type"],
        "lines": route["lines"],
        "stations": route["stations"],
        "transfers": route.get("transfers", []),
        "route": route.get("route", []),
        "time_estimate": time_est,
        "depart_time": depart_time,
        "arrive_time": arrive_time,
        "has_conflict": has_conflict,
        "conflict_titles": conflict_titles,
        "hint": (
            f"乘{', '.join(route['lines'])}，共{route['stations']}站"
            f"{'，换乘' + str(transfer_count) + '次' if transfer_count else '（直达）'}"
            f"，约{time_est['total_minutes']}分钟"
        ),
    }


# ── 多城市行程排序 ──────────────────────────────────────────────────
def sort_trips_by_efficiency(trips: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    按效率排序多个地铁行程：站数少 > 换乘少 > 时间短。
    """
    def key(t):
        return (
            t.get("stations", 999),
            len(t.get("transfers", [])),
            t.get("time_estimate", {}).get("total_minutes", 999),
        )
    return sorted(trips, key=key)

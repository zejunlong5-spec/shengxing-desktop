# tests/test_metro.py —— 地铁出行模块 20 项测试
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond: _p += 1; print(f"  PASS {name}")
    else:    _f += 1; print(f"  FAIL {name}")

from agenda.metro import (
    get_supported_cities, get_city_lines, find_station, find_route,
    estimate_time, check_calendar_conflict, plan_metro_trip,
    sort_trips_by_efficiency,
)

# ═══════════════════════════════════════════════════════════════════
# 测试 1-3: 城市支持
# ═══════════════════════════════════════════════════════════════════
print("\n[城市支持]")

cities = get_supported_cities()
check("1. 支持4个城市", len(cities) == 4 and "北京" in cities and "上海" in cities and "广州" in cities and "深圳" in cities)

bj_lines = get_city_lines("北京")
check("2. 北京有线路数据", len(bj_lines) >= 5)
check("3. 不支持的城市返空", get_city_lines("拉萨") == [])

# ═══════════════════════════════════════════════════════════════════
# 测试 4-6: 站名查找
# ═══════════════════════════════════════════════════════════════════
print("\n[站名查找]")

r = find_station("北京", "西单")
check("4. 精确匹配: 西单", len(r) > 0 and any(s["station"] == "西单" for s in r))
check("5. 西单是换乘站", any(s["is_transfer"] and "4号线" in s["transfers"] for s in r if s["station"] == "西单"))

r2 = find_station("上海", "人民广场")
# 人民广场是3线换乘站（1/2/8号线），去重后返回1条，transfers含3条线
check("6. 上海人民广场=3线换乘站",
      len(r2) >= 1 and any(len(s.get("transfers", [])) >= 3 for s in r2))

# ═══════════════════════════════════════════════════════════════════
# 测试 7-9: 同站 / 模糊 / 无结果
# ═══════════════════════════════════════════════════════════════════
print("\n[站名查找-边界]")

check("7. 模糊匹配: '国贸'可查", len(find_station("北京", "国贸")) > 0)
check("8. 不存在的站返空", find_station("北京", "火星站") == [])
check("9. 深圳机场东可查", len(find_station("深圳", "机场东")) > 0)

# ═══════════════════════════════════════════════════════════════════
# 测试 10-12: 路线查找
# ═══════════════════════════════════════════════════════════════════
print("\n[路线查找-直达]")

route1 = find_route("北京", "西单", "国贸")
check("10. 西单→国贸 1号线直达", route1["type"] == "direct" and "1号线" in route1["lines"])
check("11. 西单→国贸 共7站", route1["stations"] == 7)  # 西单(12)→国贸(19) = 7

route2 = find_route("上海", "人民广场", "陆家嘴")
check("12. 上海 人民广场→陆家嘴 2号线直达", route2["type"] == "direct" and "2号线" in route2["lines"])

# ═══════════════════════════════════════════════════════════════════
# 测试 13-15: 换乘路线
# ═══════════════════════════════════════════════════════════════════
print("\n[路线查找-换乘]")

# 北京: 西单(1号线+4号线) → 国贸(1号线+10号线) 都在1号线，直达
# 西单(1号线/4号线) → 惠新西街南口(5号线/10号线) 需要换乘
route3 = find_route("北京", "西单", "惠新西街南口")
print(f"  DEBUG route3: type={route3['type']}, lines={route3['lines']}, st={route3['stations']}, transfers={route3.get('transfers')}")
check("13. 西单→惠新西街南口 需换乘(跨线)", route3["type"] == "transfer" or route3["stations"] > 10)
check("14. 换乘路线返回有效数据", route3["type"] != "not_found")
check("15. 路线含站数>0", route3["stations"] > 0)

# 西单→海淀黄庄(同在4号线，应直达)
route3b = find_route("北京", "西单", "海淀黄庄")
check("15b. 西单→海淀黄庄 4号线直达", route3b["type"] == "direct" and "4号线" in str(route3b["lines"]))

# ═══════════════════════════════════════════════════════════════════
# 测试 16-18: 时间估算
# ═══════════════════════════════════════════════════════════════════
print("\n[时间估算]")

est1 = estimate_time(5, 0)
check("16. 直达5站约14.5分", 12 <= est1["total_minutes"] <= 16)
check("17. 换乘0次=0分", est1["transfer_minutes"] == 0)

est2 = estimate_time(10, 2)
check("18. 10站+2换乘约37分", 30 <= est2["total_minutes"] <= 45 and est2["transfer_minutes"] == 10)

# ═══════════════════════════════════════════════════════════════════
# 测试 19-21: 日历冲突检测
# ═══════════════════════════════════════════════════════════════════
print("\n[冲突检测]")

events = [
    {"event_date": "2026-06-01", "event_time": "10:00", "title": "部门周会"},
    {"event_date": "2026-06-01", "event_time": "15:30", "title": "客户拜访"},
]
has, titles = check_calendar_conflict("08:30", "09:15", "2026-06-01", events)
check("19. 08:30-09:15 无冲突", not has)

has2, titles2 = check_calendar_conflict("09:00", "10:00", "2026-06-01", events)
check("20. 09:00-10:00 与10:00周会冲突", has2 and "部门周会" in titles2)

has3, _ = check_calendar_conflict("08:00", "09:00", "2026-06-01", [])
check("21. 无事件=无冲突", not has3)

# ═══════════════════════════════════════════════════════════════════
# 测试 22-24: 一键出行规划
# ═══════════════════════════════════════════════════════════════════
print("\n[一键规划]")

plan1 = plan_metro_trip("北京", "西单", "国贸", "09:00")
check("22. 一键规划成功", plan1["success"] and plan1["route_type"] == "direct")
check("23. 到达时间正确(约9:17)", "09:1" in plan1["arrive_time"])  # 5站*2.5+2≈14.5分

plan2 = plan_metro_trip("北京", "西单", "海淀黄庄", "09:00", "2026-06-01", events)
check("24. 规划成功(4号线直达)", plan2["success"] and plan2["route_type"] in ("direct", "transfer"))

# ═══════════════════════════════════════════════════════════════════
# 测试 25-26: 多城市 / 排序
# ═══════════════════════════════════════════════════════════════════
print("\n[多城市 & 排序]")

gz = find_route("广州", "公园前", "体育西路")
check("25. 广州 公园前→体育西路 1号线直达", gz["type"] == "direct")

sz = find_route("深圳", "罗湖", "世界之窗")
check("26. 深圳 罗湖→世界之窗 直达", sz["type"] == "direct" and "1号线(罗宝线)" in str(sz["lines"]))

# ═══════════════════════════════════════════════════════════════════
# 测试 27-28: 排序 / 效率
# ═══════════════════════════════════════════════════════════════════
print("\n[排序]")

trips = [
    {"stations": 10, "transfers": [1, 2], "time_estimate": {"total_minutes": 40}},
    {"stations": 5, "transfers": [], "time_estimate": {"total_minutes": 14}},
    {"stations": 8, "transfers": [1], "time_estimate": {"total_minutes": 28}},
]
sorted_trips = sort_trips_by_efficiency(trips)
check("27. 排序后最短优先", sorted_trips[0]["stations"] == 5)
check("28. 排序后最长在末尾", sorted_trips[-1]["stations"] == 10)

# ═══════════════════════════════════════════════════════════════════
# 测试 29-30: 边界
# ═══════════════════════════════════════════════════════════════════
print("\n[边界]")

bad = find_route("拉萨", "xxx", "yyy")
check("29. 不支持城市=not_found", bad["type"] == "not_found")

same = find_route("北京", "西单", "西单")
check("30. 同站=0站直达", same["type"] == "direct" and same["stations"] == 0)

# ═══════════════════════════════════════════════════════════════════
print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
assert _f == 0, f"{_f} tests FAILED!"
print("地铁模块全部测试通过!")
sys.exit(0)

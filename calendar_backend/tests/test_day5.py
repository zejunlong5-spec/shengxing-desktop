# tests/test_day5.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Fix encoding for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond: _p += 1; print(f"  PASS {name}")
    else:    _f += 1; print(f"  FAIL {name}")

from agenda.weather import planning_hints, collect_weather, weather_score, is_extreme
from agenda.travel import (
    enumerate_routes, _seat_score, _normalize_trains,
    build_booking_plan, NullTrainSource, TRANSIT_HUBS,
)

print("[weather] 建议纯函数")
check("降水>=50->带伞", any("带伞" in h for h in planning_hints(
    {"city": "上海", "date": "2026-06-03", "precip_prob": 70, "low": 20, "high": 28})))
check("低温<=5->保暖", any("保暖" in h for h in planning_hints(
    {"city": "哈尔滨", "date": "2026-01-03", "precip_prob": 0, "low": -10, "high": 2})))
check("高温>=32->防暑", any("防暑" in h for h in planning_hints(
    {"city": "重庆", "date": "2026-07-03", "precip_prob": 10, "low": 28, "high": 38})))
check("无天气->空建议", planning_hints(None) == [])
check("温和天气->无建议", planning_hints(
    {"city": "昆明", "date": "2026-05-03", "precip_prob": 10, "low": 15, "high": 24}) == [])

print("\n[weather] 汇总兜底")
cw = collect_weather([("火星", "2026-06-03")])   # 不在 CITY_GEO -> None，不连网
check("未知城市->by_city 为 None", cw["by_city"]["火星"] is None)
check("无命中->method=unavailable", cw["method"] == "unavailable")

print("\n[weather] 天气分档")
check("晴>雨", weather_score({"condition":"晴","precip_prob":0}) >
              weather_score({"condition":"中雨","precip_prob":60}))
check("雨>雪(同档位级)", weather_score({"condition":"中雨","precip_prob":50}) >
                      weather_score({"condition":"大雪","precip_prob":50}))
check("无天气=中性60", weather_score(None) == 60)
check("大雨=极端", is_extreme({"condition":"大雨"}) is True)
check("降水>=80=极端", is_extreme({"condition":"多云","precip_prob":85}) is True)
check("晴不极端", is_extreme({"condition":"晴","precip_prob":0}) is False)

print("\n[travel] 车次归一化")
norm = _normalize_trains([{"train_no": "G2", "depart_time": "06:27",
                           "arrive_time": "12:38", "seats": {"二等座": "有"}, "has_conflict": True}])
check("字段归一", norm[0]["train_no"] == "G2" and norm[0]["depart"] == "06:27")
check("冲突标记透传", norm[0]["has_conflict"] is True)
check("归一空输入", _normalize_trains(None) == [])

print("\n[travel] seat_score 票况打分")
check("有票席别计数", _seat_score([{"seats": {"二等座": "有", "一等座": "无", "商务座": "5"}}]) == 2)
check("候补不计入", _seat_score([{"seats": {"二等座": "候补", "一等座": "--"}}]) == 0)
check("空车次->0", _seat_score([]) == 0)

print("\n[travel] 多路线 + 中转标注")
class HubSource:
    # 直达 1 个有票席别；经枢纽两段各 2 个 -> 中转短板=2 > 直达=1（中转应排前）
    def query(self, f, t, d):
        return [{"train_no": "X", "seats": {"二等座": "有", "一等座": "12"}}]
routes = enumerate_routes("上海", "西安", "2026-06-03", HubSource())
check("含直达路线", any(r["type"] == "direct" for r in routes))
check("含中转路线", any(r["type"] == "transfer" for r in routes))
check("中转路线带中转站", all(r["transfers"] for r in routes if r["type"] == "transfer"))
check("直达不带中转站", all(r["transfers"] == [] for r in routes if r["type"] == "direct"))
check("枢纽不含起终点", all("上海" not in r["transfers"] and "西安" not in r["transfers"] for r in routes))
check("按 seat_score 降序", routes == sorted(
    routes, key=lambda r: (r["seat_score"], r["type"] == "direct"), reverse=True))

print("\n[travel] train_query 降级（Null 源）")
null_routes = enumerate_routes("上海", "西安", "2026-06-03", NullTrainSource())
check("离线仍有路线选项", len(null_routes) >= 1)
check("离线 seat_score 全 0", all(r["seat_score"] == 0 for r in null_routes))
check("离线仍标中转站", all(r["transfers"] for r in null_routes if r["type"] == "transfer"))

print("\n[travel] 车次注入计划")
EV = [{"title": "去上海参加发布会", "event_date": "2026-06-03", "event_time": "14:00",
       "category": "出差", "description": "上海"}]
class FakeSource:
    def query(self, f, t, d):
        return [{"train_no": "G2", "depart": "06:27", "arrive": "12:38",
                 "duration": "06:11", "seats": {"二等座": "有"}}]
plan = build_booking_plan(EV, "北京", source=FakeSource())
check("去程含车次", plan["trips"][0]["outbound"]["candidate_trains"][0]["train_no"] == "G2")
check("trip 带 routes", len(plan["trips"][0]["routes"]) >= 1)
check("默认源车次为空", build_booking_plan(EV, "北京")["trips"][0]["outbound"]["candidate_trains"] == [])
check("免责声明仍在", "不代订" in build_booking_plan(EV, "北京")["disclaimer"])

print("\n[trip_select] 硬筛软排")
from agenda.trip_select import select_outbound, _in_period, _has_ticket
check("am 匹配上午车", _in_period("09:00","am") is True)
check("am 拒下午车", _in_period("14:00","am") is False)
check("any 不限", _in_period("23:00","any") is True)
check("有票判定", _has_ticket({"seats":{"二等座":"有"}}) is True)
check("全售罄判定", _has_ticket({"seats":{"二等座":"无","一等座":"候补"}}) is False)

# range 模式：6/3 雨 / 6/4 晴，两天都有同样的车 -> 6/4(晴)的车应排在前(天气让路)
cand = {
    "2026-06-03": [{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                    "seats":{"二等座":"有"},"route_type":"direct"}],
    "2026-06-04": [{"train_no":"G3","depart":"09:00","arrive":"11:30","duration":"02:30",
                    "seats":{"二等座":"有"},"route_type":"direct"}],
}
wx = {"2026-06-03": {"city":"上海","condition":"中雨","precip_prob":70},
      "2026-06-04": {"city":"上海","condition":"晴","precip_prob":0}}
res = select_outbound(cand, wx, mode="range", period="any")
check("range 天气好的天排第一", res["trains"][0]["date"] == "2026-06-04")
check("雨天进极端? 中雨70未达极端", res["extreme_days"] == [])

# 极端天气：6/3 大雨 -> 进 extreme_days；range 下该天车降权
cand2 = {"2026-06-03":[{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}],
         "2026-06-05":[{"train_no":"G5","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}]}
wx2 = {"2026-06-03":{"city":"上海","condition":"大雨","precip_prob":90},
       "2026-06-05":{"city":"上海","condition":"多云","precip_prob":20}}
res2 = select_outbound(cand2, wx2, mode="range", period="any")
check("大雨天进 extreme_days", any(e["date"]=="2026-06-03" for e in res2["extreme_days"]))
check("极端天被降权(多云天排前)", res2["trains"][0]["date"] == "2026-06-05")

# 硬筛优先于天气：晴天但全售罄 -> 不能入选；雨天有票 -> 入选
cand3 = {"2026-06-03":[{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}],   # 雨天有票
         "2026-06-04":[{"train_no":"G3","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"无","商务座":"候补"},"route_type":"direct"}]}  # 晴天售罄
wx3 = {"2026-06-03":{"city":"上海","condition":"小雨","precip_prob":40},
       "2026-06-04":{"city":"上海","condition":"晴","precip_prob":0}}
res3 = select_outbound(cand3, wx3, mode="range", period="any")
check("售罄车被硬筛淘汰", all(t["train_no"]!="G3" for t in res3["trains"]))
check("有票的雨天车入选", res3["trains"][0]["train_no"] == "G1")

print("\n[trip_select] day 模式退化为行程排序")
cand4 = {"2026-06-03":[
    {"train_no":"G1","depart":"09:00","arrive":"13:00","duration":"04:00","seats":{"二等座":"有"},"route_type":"transfer","transfers":["郑州东"]},
    {"train_no":"G7","depart":"10:00","arrive":"12:30","duration":"02:30","seats":{"二等座":"有","商务座":"5"},"route_type":"direct"}]}
wx4 = {"2026-06-03":{"city":"上海","condition":"多云","precip_prob":20}}
res4 = select_outbound(cand4, wx4, mode="day", period="any")
check("单日按行程分:直达短程票多的G7在前", res4["trains"][0]["train_no"] == "G7")

print("\n[trip_select] LLM 解释降级")
from agenda.trip_select import _explain_fallback
txt = _explain_fallback({"train_no":"G1","depart":"09:00","arrive":"11:30","route_type":"direct"},
                        {"city":"上海","condition":"中雨","precip_prob":70}, {"title":"发布会"})
check("模板含车次", "G1" in txt)
check("雨天模板提醒带伞", "带伞" in txt)

# ── 持久化测试（直接操作内存 SQLite，不猴补 db.get_db）──
print("\n[crud] 选定车次 + 查询历史（临时库）")
import sqlite3
from contextlib import contextmanager

_test_conn = sqlite3.connect(":memory:")
_test_conn.row_factory = sqlite3.Row

@contextmanager
def _test_db():
    try:
        yield _test_conn
        _test_conn.commit()
    except Exception as e:
        _test_conn.rollback()
        raise

# 建表（含 trip 列）
_test_conn.executescript("""
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, description TEXT DEFAULT '',
    event_date TEXT NOT NULL, event_time TEXT NOT NULL,
    category TEXT DEFAULT 'default', reminder INTEGER DEFAULT 1,
    reminded INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime')),
    trip_train_no TEXT, trip_date TEXT, trip_from TEXT,
    trip_to TEXT, trip_depart TEXT, trip_arrive TEXT
);
CREATE TABLE IF NOT EXISTS train_query_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_station TEXT NOT NULL, to_station TEXT NOT NULL,
    from_code TEXT DEFAULT '', to_code TEXT DEFAULT '',
    query_date TEXT NOT NULL, result_count INTEGER DEFAULT 0,
    method TEXT DEFAULT 'live', created_at TEXT NOT NULL
);
""")

# 用 _test_db 临时替换 crud 模块引用的 get_db
import crud as crud_mod
_orig_get_db = crud_mod.get_db
crud_mod.get_db = _test_db

_test_conn.execute("INSERT INTO events (title,event_date,event_time,description,category) VALUES (?,?,?,?,?)",
                   ("测试事件", "2026-06-03", "14:00", "上海", "出差"))

# 选定车次
ok1 = crud_mod.set_event_trip(1, {"train_no":"G2","date":"2026-06-03",
      "from":"北京南","to":"上海虹桥","depart":"06:27","arrive":"12:38"})
check("写入选定车次", ok1 is True)
ev = _test_conn.execute("SELECT * FROM events WHERE id=1").fetchone()
check("事件带回车次", ev["trip_train_no"] == "G2")
check("不含余票列", "seats" not in dict(ev) and "trip_seats" not in dict(ev))
check("取消车次置空", crud_mod.clear_event_trip(1) and
      _test_conn.execute("SELECT * FROM events WHERE id=1").fetchone()["trip_train_no"] is None)

# 查询历史
hid = crud_mod.add_query_history("北京南","上海虹桥","2026-06-03", result_count=12, method="live")
check("历史插入返回 id", isinstance(hid, int) and hid > 0)
h = crud_mod.list_query_history(5)
check("历史倒序可读", h[0]["from_station"] == "北京南" and h[0]["result_count"] == 12)
check("历史不存车次明细", "trains" not in h[0] and "seats" not in h[0])

# 恢复
crud_mod.get_db = _orig_get_db

print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
sys.exit(1 if _f else 0)

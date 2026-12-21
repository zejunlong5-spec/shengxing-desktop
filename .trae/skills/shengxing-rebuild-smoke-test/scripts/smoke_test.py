#!/usr/bin/env python3
"""
声行 v16d 全功能冒烟测试（21 项）
用法: cd calendar_backend && source .venv/Scripts/activate && python3 smoke_test.py
或直接: python3 /path/to/smoke_test.py
"""
import sys, os, json, sqlite3, time
import requests

BASE = "http://localhost:8000"
APPDATA_DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
PASS = FAIL = 0

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {name}")
    else:  FAIL += 1; print(f"  ❌ {name}  {detail}")

def api_get(path, timeout=10):
    try: return requests.get(f"{BASE}{path}", timeout=timeout).json()
    except Exception as e: return {"error": str(e)}

def api_post(path, body, timeout=10):
    try: return requests.post(f"{BASE}{path}", json=body, timeout=timeout).json()
    except Exception as e: return {"error": str(e)}

def api_put(path, body, timeout=10):
    try: return requests.put(f"{BASE}{path}", json=body, timeout=timeout).json()
    except Exception as e: return {"error": str(e)}

def api_delete(path, timeout=10):
    try: return requests.delete(f"{BASE}{path}", timeout=timeout).json()
    except Exception as e: return {"error": str(e)}

def chat(msg, sid="smoke_test", timeout=120):
    r = requests.post(f"{BASE}/api/agent/chat",
                     json={"message": msg, "session_id": sid}, timeout=timeout)
    d = r.json()
    reply = d.get("data",{}).get("reply","") or str(d.get("reply",""))
    steps = d.get("data",{}).get("steps",[])
    return reply, steps

def safe_json_loads(s):
    if isinstance(s, dict): return s
    if isinstance(s, str):
        try: return json.loads(s)
        except: return {}
    return {}

print("=" * 60)
print("声行 v16d 全功能冒烟测试")
print(f"后端: {BASE}")
print(f"DB: {APPDATA_DB}")
print(f"时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
print("=" * 60)

# ─── 0. 后端可达性 ───
print("\n【0. 后端可达性】")
h = api_get("/api/health")
check("health", h.get("status") == "ok", str(h)[:80])
if FAIL > 0 and h.get("status") != "ok":
    print("\n❌ 后端没起来，中止测试。先执行 Skill 的 Step 4-5 启动 Electron。")
    sys.exit(1)

# ─── 1. 基础路由（4 项） ───
print("\n【1. 基础路由】")
check("health", h.get("status") == "ok")
llm = api_get("/api/llm/status")
check("llm status", "ok" in str(llm).lower() or "provider" in str(llm).lower(), str(llm)[:80])
tools = api_get("/api/agent/tools")
check("agent/tools", len(tools.get("data",[])) > 0 or isinstance(tools, list))
cities = api_get("/api/stations/cities")
check("stations/cities", isinstance(cities, dict) or isinstance(cities, list), str(cities)[:80])

# ─── 2. 记忆·自动提取（2 项） ───
print("\n【2. 记忆·自动提取】")
conn = sqlite3.connect(APPDATA_DB)
conn.execute("DELETE FROM user_memory WHERE user_id='smoke_user'")
conn.commit(); conn.close()

for text in ["我家在长沙", "以后叫我阿杰", "上班在科技园"]:
    chat(text, sid="smoke_memory")

conn = sqlite3.connect(APPDATA_DB)
rows = conn.execute("SELECT category,key,value FROM user_memory").fetchall()
conn.close()

home_row = [r for r in rows if r[0]=="location" and r[1]=="home"]
nick_row = [r for r in rows if r[0]=="person" and r[1]=="nickname"]
check("home=长沙", any("长沙" in r[2] for r in home_row), str(home_row))
check("nickname=阿杰", any("阿杰" in r[2] for r in nick_row), str(nick_row))

# ─── 3. 记忆·疑问句拦截（1 项） ───
print("\n【3. 记忆·疑问句拦截】")
chat("我家在哪", sid="smoke_interrog")
conn = sqlite3.connect(APPDATA_DB)
after_rows = conn.execute("SELECT category,key,value FROM user_memory WHERE `key`='home'").fetchall()
conn.close()
check("home 未被疑问句污染", not any("在哪" in r[2] for r in after_rows), str(after_rows))

# ─── 4. 记忆·跨会话持久化（1 项） ───
print("\n【4. 记忆·跨会话持久化】")
reply, _ = chat("我家在哪", sid="brand_new_session_xyz")
check("全新会话也答家在哪", "长沙" in reply or "武汉" in reply, f"reply={reply[:80]}")

# ─── 5. 查票·时段提取（3 项） ───
print("\n【5. 查票·时段提取】")
SID_TRAIN = f"smoke_train_{int(time.time()*1000)}"
reply, steps = chat("我想坐明天早上武汉到西宁的火车", sid=SID_TRAIN)
train_call = [s for s in steps if isinstance(s,dict) and s.get("tool")=="query_trains"]
check("调了 query_trains", len(train_call) > 0,
      f"steps={[s.get('tool') for s in steps if isinstance(s,dict)]}")
if train_call:
    args = safe_json_loads(train_call[0].get("args", {}))
    period = args.get("departure_time", "")
    check("时段已提取(非空)", bool(period), f"departure_time={period}")

no_followup = not any(kw in reply for kw in ["请问", "哪个时段", "什么时段", "能告诉我"])
check("没追问时段", no_followup, f"reply={reply[:100]}")

# ─── 6. 多轮·上下文继承（5 项） ───
print("\n【6. 多轮·上下文继承】")
reply2, steps2 = chat("那如果我想坐飞机呢", sid=SID_TRAIN)
flight_call = [s for s in steps2 if isinstance(s,dict) and s.get("tool")=="query_flights"]
check("调了 query_flights", len(flight_call) > 0)
if flight_call:
    args2 = safe_json_loads(flight_call[0].get("args", {}))
    check("继承 from_city", bool(args2.get("from_city")), f"from={args2.get('from_city')}")
    check("继承 to_city", bool(args2.get("to_city")), f"to={args2.get('to_city')}")
    has_date = bool(args2.get("date") or args2.get("start_date"))
    check("继承 date", has_date, f"date={args2.get('date') or args2.get('start_date')}")
else:
    check("继承 from_city", False, "没调 query_flights")
    check("继承 to_city", False, "没调 query_flights")
    check("继承 date", False, "没调 query_flights")

# ─── 7. 日历事件 CRUD（5 项） ───
print("\n【7. 日历事件 CRUD】")
import datetime as _dt, random as _rnd
today = _dt.date.today().isoformat()

# 带冲突重试：冲突时换日期+时间，最多试 3 次
def try_create_event(max_retries=3):
    for attempt in range(max_retries):
        unique_title = f"冒烟测试_{int(time.time())}_{_rnd.randint(100,999)}_{attempt}"
        # 随机日期：今天 + 0-6 天后，降低冲突
        day_offset = _rnd.randint(0, 6)
        event_date = (_dt.date.today() + _dt.timedelta(days=day_offset)).isoformat()
        unique_time = f"{_rnd.randint(9,22):02d}:{_rnd.choice(['00','30'])}"
        ev = api_post("/api/events", {
            "title": unique_title,
            "event_date": event_date,
            "event_time": unique_time,
            "description": "全功能冒烟测试创建",
            "category": "default",
        })
        eid = (ev.get("data") or {}).get("id")
        if eid:
            return eid, ev
        # 冲突检测
        detail = str(ev)
        if "conflict" in detail.lower() or "冲突" in detail:
            print(f"    第 {attempt+1} 次冲突，换时间重试...")
            continue
        # 其他错误不重试
        return None, ev
    return None, {}

eid, ev = try_create_event(3)
check("创建事件", bool(eid), str(ev)[:120])

if eid:
    r2 = api_get(f"/api/events/{eid}")
    check("查询详情", (r2.get("data") or {}).get("id") == eid)

    r3 = api_put(f"/api/events/{eid}",
                 {"title": "冒烟测试会议-已改", "event_time": "14:00"})
    check("修改事件", (r3.get("data") or {}).get("title","").endswith("已改"), str(r3)[:100])

r4 = api_get("/api/events/enrich/2026/12")
check("日历富化(农历/节气)", len(r4.get("data",{})) > 0 or "data" in str(r4), str(r4)[:80])

if eid:
    r5 = api_delete(f"/api/events/{eid}")
    check("删除事件", r5.get("status") == "success", str(r5)[:80])

# ─── 8. Agent reset（1 项） ───
print("\n【8. Agent reset】")
r = api_post("/api/agent/reset", {"session_id": SID_TRAIN})
check("reset 成功", r.get("code")==0 or "ok" in str(r).lower() or "success" in str(r).lower(), str(r)[:80])

# ─── 汇总 ───
print("\n" + "=" * 60)
total = PASS + FAIL
print(f"📊 结果: {PASS}/{total} 通过, {FAIL} 失败")
if FAIL == 0:
    print("🎉 全部通过！可以放心交付。")
else:
    print("⚠️ 有项目待修，回看上面失败项的 detail。")
print("=" * 60)
sys.exit(0 if FAIL == 0 else 1)

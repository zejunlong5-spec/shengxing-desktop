#!/usr/bin/env python3
"""机票订票专项测试（5 项）"""
import sys, json, time, random
import requests

BASE = "http://localhost:8000"
PASS = FAIL = 0

def check(n, ok, d=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {n}")
    else:  FAIL += 1; print(f"  ❌ {n}  {d}")

def chat(msg, sid, timeout=120):
    r = requests.post(f"{BASE}/api/agent/chat",
                     json={"message": msg, "session_id": sid}, timeout=timeout)
    d = r.json()
    return (d.get("data",{}).get("reply","") or str(d.get("reply","")),
            d.get("data",{}).get("steps",[]))

def sj(s):
    if isinstance(s, dict): return s
    if isinstance(s, str):
        try: return json.loads(s)
        except: return {}
    return {}

print("═"*50); print("机票订票专项测试"); print("═"*50)

try:
    h = requests.get(f"{BASE}/api/health", timeout=5).json()
    assert h.get("status") == "ok"
except:
    print("❌ 后端没起来"); sys.exit(1)

sid = f"flight_{int(time.time()*1000)}"

print("\n【机票：明天北京→广州，早上】")
reply, steps = chat("帮我查明天早上北京飞广州的机票", sid=sid)

calls = [s for s in steps if isinstance(s,dict) and s.get("tool")=="query_flights"]
check("LLM 调了 query_flights", len(calls)>0,
      f"steps={[s.get('tool') for s in steps if isinstance(s,dict)]}")

if calls:
    a = sj(calls[0].get("args",{}))
    check("from_city 已填", bool(a.get("from_city")), f"from={a.get('from_city')}")
    check("to_city 已填", bool(a.get("to_city")), f"to={a.get('to_city')}")
    check("date 已填", bool(a.get("date") or a.get("start_date")), f"date={a.get('date') or a.get('start_date')}")
    check("departure_time 已填", bool(a.get("departure_time")))
    
    # 多轮：换目的地，应该继承 from/date
    print("\n【多轮：那改去上海呢】")
    r2, s2 = chat("那改去上海呢", sid=sid)
    calls2 = [s for s in s2 if isinstance(s,dict) and s.get("tool")=="query_flights"]
    check("多轮调了 query_flights", len(calls2)>0)
    if calls2:
        a2 = sj(calls2[0].get("args",{}))
        # from_city 应保留北京
        from_ok = a2.get("from_city") and "北京" in a2.get("from_city","")
        check("继承 from_city(北京)", from_ok, f"from={a2.get('from_city')}")
else:
    check("from_city 已填", False, "没调")
    check("to_city 已填", False, "没调")
    check("date 已填", False, "没调")
    check("departure_time 已填", False, "没调")

print("\n" + "="*50)
print(f"📊 机票订票测试: {PASS}/{PASS+FAIL} 通过")
print("="*50)
sys.exit(0 if FAIL==0 else 1)

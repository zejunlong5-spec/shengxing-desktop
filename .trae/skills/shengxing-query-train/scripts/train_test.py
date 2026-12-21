#!/usr/bin/env python3
"""
火车订票专项测试（6 项）
- 时段提取
- 无追问
- 工具调用
- 参数完整性
- 多轮继承
"""
import sys, os, json, time, datetime
import requests

BASE = "http://localhost:8000"
PASS = FAIL = 0

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {name}")
    else:  FAIL += 1; print(f"  ❌ {name}  {detail}")

def chat(msg, sid="train_test", timeout=120):
    r = requests.post(f"{BASE}/api/agent/chat",
                     json={"message": msg, "session_id": sid}, timeout=timeout)
    d = r.json()
    reply = d.get("data",{}).get("reply","") or str(d.get("reply",""))
    steps = d.get("data",{}).get("steps",[])
    return reply, steps

def safe_json(s):
    if isinstance(s, dict): return s
    if isinstance(s, str):
        try: return json.loads(s)
        except: return {}
    return {}

print("═" * 50)
print("火车订票专项测试")
print(f"后端: {BASE}")
print(f"时间: {time.strftime('%H:%M:%S')}")
print("═" * 50)

# 健康检查
try:
    h = requests.get(f"{BASE}/api/health", timeout=5).json()
    if h.get("status") != "ok":
        print(f"❌ 后端没起来！先执行 shengxing-rebuild-smoke-test")
        sys.exit(1)
except Exception as e:
    print(f"❌ 连不上后端: {e}")
    sys.exit(1)

print(f"✅ 后端就绪 pid={h.get('pid')}")

# 唯一 session（避免残留历史）
sid = f"train_{int(time.time()*1000)}"

# ─── 1-5. 查票 ───
print("\n【查票：明天早上武汉→西宁】")
reply, steps = chat("我想坐明天早上武汉到西宁的火车", sid=sid)

train_call = [s for s in steps if isinstance(s,dict) and s.get("tool")=="query_trains"]
check("LLM 调了 query_trains", len(train_call) > 0,
      f"steps={[s.get('tool') for s in steps if isinstance(s,dict)]}")

if train_call:
    args = safe_json(train_call[0].get("args", {}))
    period = args.get("departure_time", "")
    check("时段已提取", bool(period), f"departure_time={period}")
    check("from_station 已填", bool(args.get("from_station")), f"from={args.get('from_station')}")
    check("to_station 已填", bool(args.get("to_station")), f"to={args.get('to_station')}")
    check("start_date 已填", bool(args.get("start_date")), f"date={args.get('start_date')}")
else:
    check("时段已提取", False, "没调 query_trains")
    check("from_station 已填", False, "没调 query_trains")
    check("to_station 已填", False, "没调 query_trains")
    check("start_date 已填", False, "没调 query_trains")

no_followup = not any(kw in reply for kw in ["请问", "哪个时段", "什么时段", "能告诉我"])
check("没追问时段", no_followup, f"reply={reply[:100]}")

has_train = bool(train_call) and (
    bool(args.get("from_station")) if train_call else False
)
check("LLM 给出车次", bool(reply and ("G" in reply or "D" in reply)), f"reply={reply[:100]}")

# ─── 6. 多轮继承 ───
print("\n【多轮：那坐飞机呢】")
reply2, steps2 = chat("那如果我想坐飞机呢", sid=sid)
flight_call = [s for s in steps2 if isinstance(s,dict) and s.get("tool")=="query_flights"]
check("LLM 调了 query_flights", len(flight_call) > 0)
if flight_call:
    args2 = safe_json(flight_call[0].get("args", {}))
    check("继承 from_city", bool(args2.get("from_city")), f"from={args2.get('from_city')}")
    check("继承 to_city", bool(args2.get("to_city")), f"to={args2.get('to_city')}")
    check("继承 date", bool(args2.get("date") or args2.get("start_date")))
else:
    check("继承 from_city", False, "没调 query_flights")
    check("继承 to_city", False, "没调 query_flights")
    check("继承 date", False, "没调 query_flights")

print("\n" + "="*50)
print(f"📊 火车订票测试: {PASS}/{PASS+FAIL} 通过")
if FAIL == 0: print("🎉 全部通过！")
else: print("⚠️ 上方有 ❌ 项")
print("="*50)
sys.exit(0 if FAIL == 0 else 1)

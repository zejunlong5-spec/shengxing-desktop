#!/usr/bin/env python3
"""日历日程专项测试（5 项）"""
import sys, json, time, datetime, random, sqlite3
import requests

BASE = "http://localhost:8000"
PASS = FAIL = 0

def check(n, ok, d=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {n}")
    else:  FAIL += 1; print(f"  ❌ {n}  {d}")

print("═"*50); print("日历日程专项测试"); print("═"*50)
try:
    assert requests.get(f"{BASE}/api/health", timeout=5).json().get("status")=="ok"
except:
    print("❌ 后端没起来"); sys.exit(1)

def gen_event():
    """生成低冲突事件"""
    day = datetime.date.today() + datetime.timedelta(days=random.randint(0,14))
    tm = f"{random.randint(9,22):02d}:{random.choice(['00','30'])}"
    title = f"日程测试_{int(time.time())}_{random.randint(100,999)}"
    return {"title":title,"event_date":day.isoformat(),"event_time":tm,"description":"日程专项测试","category":"default"}

# 1. 创建（带冲突重试）
print("\n【1. 创建事件】")
eid = None
for attempt in range(3):
    ev = requests.post(f"{BASE}/api/events", json=gen_event(), timeout=10).json()
    eid = (ev.get("data") or {}).get("id")
    if eid: break
    if "conflict" in str(ev).lower() or "冲突" in str(ev):
        print(f"    第 {attempt+1} 次冲突，换时间...")
check("创建事件", bool(eid), str(ev)[:100])

# 2. 查询详情
print("\n【2. 查询详情】")
if eid:
    r = requests.get(f"{BASE}/api/events/{eid}", timeout=10).json()
    check("查询详情", (r.get("data") or {}).get("id") == eid)

# 3. 修改
print("\n【3. 修改事件】")
if eid:
    r3 = requests.put(f"{BASE}/api/events/{eid}", json={"title":"日程测试-已改","event_time":"18:00"}, timeout=10).json()
    check("修改事件", (r3.get("data") or {}).get("title","").endswith("已改"))

# 4. 冲突检测（同时间再建）
print("\n【4. 冲突检测】")
if eid:
    first = requests.get(f"{BASE}/api/events/{eid}", timeout=10).json().get("data",{})
    body = {"title":"日程测试-冲突","event_date":first.get("event_date",""),"event_time":first.get("event_time","18:00"),"category":"default"}
    r4 = requests.post(f"{BASE}/api/events", json=body, timeout=10).json()
    has_conflict = "conflict" in str(r4).lower() or "冲突" in str(r4)
    check("同时间返回 409", has_conflict, str(r4)[:100])

# 5. 删除
print("\n【5. 删除事件】")
if eid:
    r5 = requests.delete(f"{BASE}/api/events/{eid}", timeout=10).json()
    check("删除事件", r5.get("status")=="success" or str(r5).find("成功")>=0)

print("\n" + "="*50)
print(f"📊 日历日程测试: {PASS}/{PASS+FAIL} 通过")
print("="*50)
sys.exit(0 if FAIL==0 else 1)

#!/usr/bin/env python3
"""QA 角色实时回归（不调 LLM、不写长期数据，创建的事件会删除）"""
import sys, json, time, random, datetime, urllib.request

BASE = "http://localhost:8000"
PASS = FAIL = 0

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1; print(f"  OK  {name}")
    else:
        FAIL += 1; print(f"  FAIL {name} {detail}")

def call(method, path, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"error": str(e)}

print("=== QA 实时回归 ===")
h = call("GET", "/api/health")
check("health ok", h.get("status") == "ok", str(h)[:80])
tools = json.dumps(call("GET", "/api/agent/tools"), ensure_ascii=False)
check("关键工具注册", all(t in tools for t in ["query_trains", "query_flights", "create_event"]),
      tools[:80])

title = f"QA实时回归-{int(time.time())}"
day = (datetime.date.today() + datetime.timedelta(days=random.randint(0, 6))).isoformat()
tm = f"{random.randint(9, 22):02d}:{random.choice(['00', '30'])}"
eid = None
for _ in range(3):
    ev = call("POST", "/api/events", {"title": title, "event_date": day, "event_time": tm,
                                      "description": "QA probe", "category": "default"})
    eid = (ev.get("data") or {}).get("id")
    if eid:
        break
    if "conflict" in str(ev).lower() or "冲突" in str(ev):
        tm = f"{random.randint(9, 22):02d}:{random.choice(['00', '30'])}"
        continue
    break
check("创建事件", bool(eid), str(ev)[:100])
if eid:
    got = call("GET", f"/api/events/{eid}")
    check("查询事件", (got.get("data") or {}).get("id") == eid)
    upd = call("PUT", f"/api/events/{eid}", {"title": title + "-改", "event_time": "14:00"})
    check("修改事件", (upd.get("data") or {}).get("title", "").endswith("-改"), str(upd)[:80])
    dele = call("DELETE", f"/api/events/{eid}")
    check("删除事件", dele.get("status") == "success", str(dele)[:80])

print(f"QA 回归: {PASS}/{PASS+FAIL} 通过")
sys.exit(0 if FAIL == 0 else 1)

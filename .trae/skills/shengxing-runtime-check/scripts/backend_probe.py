#!/usr/bin/env python3
"""后端角色实时探测（不调 LLM、不写业务数据）
消费 role_inbox/后端工程师.jsonl 里的派单：
  - payload.probe 指明要复查的探测名（query_trains / query_flights 等）
  - 有 inbox 问题时，除了常规探测外，再跑一次针对性复查
  - 复查后清空收件箱（team_events.jsonl 里的事件流保留供追溯）
"""
import os, sys, json, sqlite3, urllib.request

BASE = "http://localhost:8000"
DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
PASS = FAIL = 0

# ── role_bus 加载（与 cleaner.py / docs_audit.py 同款模式）─────────
def _load_role_bus():
    here = os.path.dirname(os.path.abspath(__file__))
    # 从 runtime-check/scripts → 向上 3 层到 agent-team/scripts/role_bus.py
    for rel in ("../../../agent-team/scripts/role_bus.py",
                "../../../../agent-team/scripts/role_bus.py",
                "../agent-team/scripts/role_bus.py"):
        p = os.path.normpath(os.path.join(here, rel))
        if os.path.exists(p):
            try:
                import importlib.util as _iu
                spec = _iu.spec_from_file_location("role_bus", p)
                bus = _iu.module_from_spec(spec)
                spec.loader.exec_module(bus)
                return bus
            except Exception:
                return None
    return None

def _consume_inbox(bus):
    """读后端工程师收件箱，跑针对性复查；返回复查结果 dict。"""
    results = []
    if not bus:
        return results
    records = bus.inbox_read("后端工程师")
    if not records:
        return results
    print(f"\n📥 后端工程师收件箱有 {len(records)} 条待处理，开始针对性复查")
    for r in records:
        sev = r.get("severity", "info")
        msg = r.get("msg", "")
        payload = r.get("payload", {}) if isinstance(r, dict) else {}
        fix = payload.get("fix_hint", payload.get("action", "")) if isinstance(payload, dict) else ""
        print(f"  [{sev.upper()}] {msg[:100]}")

        probe_name = (payload or {}).get("probe", "") if isinstance(payload, dict) else ""
        ok, detail = True, ""

        # 已知探测名 → 针对性复查
        if probe_name == "query_trains" or "query_trains" in msg:
            s, _ = get("/api/agent/tools")
            ok = "query_trains" in json.dumps(_, ensure_ascii=False)
            detail = "工具注册 OK" if ok else "工具未注册"
        elif probe_name == "query_flights" or "query_flights" in msg:
            s, _ = get("/api/agent/tools")
            ok = "query_flights" in json.dumps(_, ensure_ascii=False)
            detail = "工具注册 OK" if ok else "工具未注册"
        elif probe_name == "health" or "超时" in msg or "超时" in (fix or ""):
            s, d = get("/api/health")
            ok = s == 200 and d.get("status") == "ok"
            detail = f"health={s} status={d.get('status')}"
        else:
            # 未知 → 跑全量 health 做兜底
            s, d = get("/api/health")
            ok = s == 200
            detail = f"全量 health 兜底: {s}"

        print(f"    → 复查: {'✅ 通过' if ok else '❌ 仍有问题'} ({detail})")
        results.append({"ts": r.get("ts"), "probe": probe_name or "unknown",
                        "ok": ok, "detail": detail, "fix_hint": fix})

    # 处理完清空收件箱
    bus.inbox_clear(target="后端工程师")
    print(f"📮 后端工程师收件箱已清空 {len(records)} 条")
    return results

def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1; print(f"  OK  {name}")
    else:
        FAIL += 1; print(f"  FAIL {name} {detail}")

def get(path, timeout=5):
    try:
        with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return 0, {"error": str(e)}

print("=== 后端实时探测 ===")

# ── 先消费收件箱（在常规探测之前，这样常规探测结果能体现修复效果）──
_bus = _load_role_bus()
_inbox_results = _consume_inbox(_bus)

code, d = get("/api/health")
check("health 200 + status ok", code == 200 and d.get("status") == "ok", str(d)[:100])

code, tools = get("/api/agent/tools")
text = json.dumps(tools, ensure_ascii=False)
for t in ["query_trains", "query_flights", "create_event", "remember"]:
    check(f"工具 {t} 已注册", t in text)

code, cities = get("/api/stations/cities")
check("城市/车站接口可用", code == 200 and bool(cities), str(cities)[:80])

code, llm = get("/api/llm/status")
check("LLM 状态接口可用", code == 200, str(llm)[:80])

if os.path.exists(DB):
    conn = sqlite3.connect(DB)
    try:
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        check("DB integrity_check=ok", ic == "ok", str(ic))
        n = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
        check("user_memory 表可读", n >= 0, f"count={n}")
    finally:
        conn.close()
else:
    check("DB 文件存在", False, DB)

print(f"后端探测: {PASS}/{PASS+FAIL} 通过")

# inbox 里如果还有没修好的，也贡献退出码
_inbox_fail = [r for r in _inbox_results if not r.get("ok")]
if _inbox_fail:
    print(f"  📮 inbox 遗留未修复 {len(_inbox_fail)} 条（已消费但复查仍 FAIL）")
    for r in _inbox_fail:
        print(f"    - {r.get('probe')}: {r.get('detail')}")
    FAIL += len(_inbox_fail)

sys.exit(0 if FAIL == 0 else 1)

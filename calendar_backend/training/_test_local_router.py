"""local_router 隔离测试：默认关闭 / 参数归一化 / live 调用 / run_agent 集成。"""
import asyncio, os, sys, tempfile, json
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DB_PATH", str(Path(tempfile.gettempdir()) / "local_router_test.db"))

from agent import local_router as R

def unit():
    print("enabled(default) =", R.is_enabled())
    cases = [
        ("query_flight_status", {"flight": "mu5101"}, True),   # 别名 -> flight_no
        ("query_flight_status", {}, False),                    # 缺航班号
        ("query_weather", {"city": "北京", "unit": "c"}, True),# 丢弃幻觉 unit
        ("query_weather", {}, False),                          # 缺城市
        ("search_poi", {"query": "厕所"}, True),               # 别名 -> keyword
        ("navigate_to", {}, False),                            # 缺目的地
        ("get_current_time", {"unit": "day"}, True),           # 无参数工具，丢弃 unit
        ("create_event", {"title": "x"}, False),               # 写操作拒绝
        ("remember", {"key": "家", "value": "北京"}, False),    # 本版白名单不含 remember
        ("recall", {"query": "偏好"}, True),
    ]
    ok = 0
    for name, args, expect in cases:
        got = R.normalize_call(name, args)
        passed = (got is not None) == expect
        ok += passed
        print(f"  [{'PASS' if passed else 'FAIL'}] {name} {args} -> {got}")
    print(f"unit {ok}/{len(cases)}")
    return ok == len(cases)

def stats_unit():
    R.reset_stats()
    R._stats.record_attempt()
    R._stats.record_hit("query_weather", 12.0)
    R._stats.record_attempt()
    R._stats.record_fallback("no_tool", 8.0)
    snap = R.get_stats_snapshot()
    ok = (snap["attempted"] == 2 and snap["hit_total"] == 1
          and snap["fallback_total"] == 1
          and snap["hits_by_tool"].get("query_weather") == 1
          and snap["fallbacks_by_reason"].get("no_tool") == 1
          and snap["avg_latency_ms"] == 10.0)
    snap_after = R.get_stats_snapshot()  # 读不应改变计数
    ok = ok and snap_after["attempted"] == 2
    R.reset_stats()
    print(f"  stats_unit {'PASS' if ok else 'FAIL'} snap={snap}")
    return ok

async def live():
    os.environ["SHENGXING_LOCAL_ROUTER_ENABLED"] = "1"
    os.environ["SHENGXING_LOCAL_ROUTER_URL"] = "http://127.0.0.1:8001/v1"
    for text in ["我之前说的偏好是什么", "北京今天天气怎么样", "讲个笑话"]:
        resp = await R.first_tool_response(text)
        if resp:
            print(f"  {text!r} -> {resp.tool_calls[0]['name']} {resp.tool_calls[0]['arguments']}")
        else:
            print(f"  {text!r} -> None（回退老师/无工具）")
    print("  stats snapshot:", R.get_stats_snapshot())

async def agent_e2e():
    os.environ["SHENGXING_LOCAL_ROUTER_ENABLED"] = "1"
    os.environ["SHENGXING_LOCAL_ROUTER_URL"] = "http://127.0.0.1:8001/v1"
    from db import init_db
    init_db()
    from agent.agent import run_agent, reset_session
    sid = "local-router-e2e"
    reset_session(sid)
    res = await run_agent("我之前说的偏好是什么", session_id=sid)
    print("  steps:", json.dumps(res.get("steps"), ensure_ascii=False)[:500])
    print("  reply:", (res.get("reply") or "")[:160])
    routed = any(s.get("routed_by") == "local_v10" for s in res.get("steps", []))
    print("  routed_by_local =", routed)
    return routed

if __name__ == "__main__":
    assert unit(), "unit failed"
    assert stats_unit(), "stats_unit failed"
    if "--live" in sys.argv:
        asyncio.run(live())
    if "--agent" in sys.argv:
        ok = asyncio.run(agent_e2e())
        print("AGENT_E2E", "PASS" if ok else "FAIL")

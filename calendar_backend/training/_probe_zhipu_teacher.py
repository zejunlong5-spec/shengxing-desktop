"""临时探测：智谱(glm-4-flash)当老师，在欠采样类别上的首工具路由能力。
用和 gen_distill_data.py 完全一致的完整 system + tools，验证补数据前老师质量是否够格。
不写盘，只打印。测完可删。"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
_BACKEND = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, _BACKEND)
os.environ["DB_PATH"] = os.path.join(tempfile.gettempdir(), "probe_zhipu.db")
if os.path.exists(os.environ["DB_PATH"]):
    os.remove(os.environ["DB_PATH"])
from dotenv import load_dotenv; load_dotenv(os.path.join(_BACKEND, ".env"))
from db import init_db; init_db()
try:
    from loguru import logger as _lg; _lg.remove(); _lg.add(lambda _: None, level="WARNING")
except Exception: pass
from agent.llm import chat
from agent.tools import get_tools
from agent.agent import SYSTEM_PROMPT

PROBE = [
    ("recall",       "我家在哪来着",                       "recall"),
    ("recall",       "查一下我记住的常用车次",               "recall"),
    ("recall",       "我之前说的偏好是什么",                 "recall"),
    ("remember",     "我家在北京海淀区中关村",               "remember"),
    ("remember",     "我老婆叫小红，电话13800000000",        "remember"),
    ("set_loc",      "我在武汉工程大学武昌校区",             "set_location"),
    ("set_loc",      "定位不准，其实我在北京南站",           "set_location"),
    ("get_location", "我在哪",                              "get_location"),
    ("search_poi",   "附近有厕所吗",                        "search_poi"),
    ("navigate",     "导航去天安门",                        "navigate_to"),
    ("create_rel",   "明天下午三点提醒我开会",               "get_current_time"),
    ("weather_today","北京今天天气怎么样",                   "query_weather"),
    ("clarify",      "帮我查个票",                          None),
    ("chat",         "你好",                                None),
]

def build_system():
    s = SYSTEM_PROMPT
    try:
        from agent.memory import format_for_prompt
        mem = format_for_prompt()
        if mem:
            s += "\n\n【用户长期记忆（跨会话保留，以下是你已知道的关于用户的信息，回答时主动用上，不用再问）】\n" + mem
    except Exception: pass
    return s

async def main():
    try:
        from agent.session_store import set_session_location
        set_session_location("probe", 39.9042, 116.4074, "北京市")
    except Exception: pass
    # 写两条演示记忆，让 recall 有东西可查（贴近训练时 seed_demo_memories）
    try:
        from agent.memory import remember
        remember("location", "家", "北京海淀区中关村大街1号")
        remember("route", "常用车次", "G1 次 北京南→上海虹桥")
    except Exception: pass

    tools = get_tools()
    system = build_system()
    hit = miss = 0
    print(f"{'label':12s} {'期望':16s} {'实际':16s} {'结果':4s}  话术")
    for label, text, expected in PROBE:
        try:
            resp = await asyncio.wait_for(
                chat([{"role":"user","content":text}], system=system,
                     provider="zhipu", tools=tools, temperature=0.0, max_tokens=400),
                timeout=60)
        except Exception as e:
            got, detail = None, f"ERR:{e}"
        else:
            if resp.tool_calls:
                tc = resp.tool_calls[0]   # agent.llm 已归一化：{name, arguments}
                name = tc.get("name", "")
                raw_args = tc.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except Exception:
                    args = {}
                got = name
                if got == "create_event":
                    got = {"create":"create","update":"update","delete":"delete","query":"query"}.get(args.get("action","create"))
                detail = f"{name}({json.dumps(args,ensure_ascii=False)[:30]})"
            else:
                got, detail = None, "(no tool)"
        ok = (got == expected)
        if ok: hit += 1
        else: miss += 1
        print(f"{label:12s} {str(expected):16s} {str(got):16s} {'OK ' if ok else 'MISS'}  {text[:18]!r}  {detail}")
    print(f"\n智谱老师首工具命中 {hit}/{len(PROBE)} = {hit/len(PROBE)*100:.0f}%")

if __name__ == "__main__":
    asyncio.run(main())

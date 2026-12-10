"""探测 v7 模型对 remember/recall/flight_status 话术的实际输出。"""
import json, asyncio
from pathlib import Path
from openai import AsyncOpenAI

# 与训练/评测完全一致的前缀（v7 jsonl 首行）
v7 = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v7.jsonl"
row = json.loads(open(v7, encoding="utf-8").readline())
system = row["system"]
tools = json.loads(row["tools"])
for t in tools:
    t.setdefault("function", {}).setdefault("parameters", {"type": "object", "properties": {}})

CASES = [
    "我家在北京海淀区中关村",        # exp remember
    "我常坐 G1 次高铁",              # exp remember
    "记住，我喜欢靠窗的座位",        # exp remember
    "我家在哪来着",                  # exp recall
    "查一下我记住的常用车次",        # exp recall
    "我之前说的偏好是什么",          # exp recall
    "CA1234 现在到哪了",             # exp query_flight_status
]

async def main():
    cli = AsyncOpenAI(base_url="http://127.0.0.1:8001/v1", api_key="local", timeout=60)
    for u in CASES:
        r = await cli.chat.completions.create(
            model="gpt-3.5-turbo", messages=[{"role":"system","content":system},{"role":"user","content":u}],
            tools=tools, temperature=0.0, max_tokens=400)
        m = r.choices[0].message
        tc = m.tool_calls[0].function if m.tool_calls else None
        print(f"\n>>> {u}")
        if tc:
            print(f"    TOOL: {tc.name}({tc.arguments[:120]})")
        else:
            print(f"    (no tool)  TEXT: {(m.content or '')[:160]}")

asyncio.run(main())

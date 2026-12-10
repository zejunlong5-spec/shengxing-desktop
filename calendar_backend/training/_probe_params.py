"""验证假设：空 parameters schema 是否抑制了 remember/recall 调用。
对比同一话术下，工具带空 schema vs 带真实 schema 的输出。"""
import json, asyncio
from pathlib import Path
from openai import AsyncOpenAI

v8 = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v8.jsonl"
row = json.loads(open(v8, encoding="utf-8").readline())
system = row["system"]
tools_empty = json.loads(row["tools"])
for t in tools_empty:
    t.setdefault("function", {}).setdefault("parameters", {"type": "object", "properties": {}})

# 给 remember/recall 一个真实 schema（其余保持空），模拟训练时见过的参数
tools_real = json.loads(json.dumps(tools_empty))
for t in tools_real:
    fn = t["function"]
    if fn["name"] == "remember":
        fn["parameters"] = {"type": "object", "properties": {
            "key": {"type": "string"}, "value": {"type": "string"}, "category": {"type": "string"}}}
    elif fn["name"] == "recall":
        fn["parameters"] = {"type": "object", "properties": {"query": {"type": "string"}}}

CASES = ["我家在北京海淀区中关村", "我常坐 G1 次高铁", "记住，我喜欢靠窗的座位",
         "我家在哪来着", "查一下我记住的常用车次", "附近有厕所吗"]

async def call(cli, u, tools, label):
    r = await cli.chat.completions.create(
        model="gpt-3.5-turbo", messages=[{"role":"system","content":system},{"role":"user","content":u}],
        tools=tools, temperature=0.0, max_tokens=300)
    m = r.choices[0].message
    tc = m.tool_calls[0].function if m.tool_calls else None
    out = f"{tc.name}({tc.arguments[:90]})" if tc else f"(no tool) {(m.content or '')[:70]}"
    print(f"  [{label:5s}] {out}")

async def main():
    cli = AsyncOpenAI(base_url="http://127.0.0.1:8001/v1", api_key="local", timeout=60)
    for u in CASES:
        print(f"\n>>> {u}")
        await call(cli, u, tools_empty, "空")
        await call(cli, u, tools_real, "真实")

asyncio.run(main())

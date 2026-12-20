"""校验生成的 SFT 数据格式与分布。ASCII 输出。"""
import json, os, collections
os.environ["PYTHONUTF8"] = "1"
P = r"D:\timeplay\TimePlay\calendar_backend\training\data\shengxing_toolcall.jsonl"
lines = open(P, encoding="utf-8").read().splitlines()
print(f"[INFO] total lines: {len(lines)}")
bad = 0
with_tool = 0
no_tool_chat = 0
first_tool = collections.Counter()
pos_violations = 0
mem_in_system = 0
tools_count_ok = 0
samples = []
for ln in lines:
    try:
        rec = json.loads(ln)
    except Exception:
        bad += 1; continue
    samples.append(rec)
    convs = rec.get("conversations", [])
    # 位置规则：奇数位 human/observation，偶数位 gpt/function_call
    for i, c in enumerate(convs):
        f = c.get("from")
        odd_ok = (i % 2 == 1) and f in ("human", "observation")
        even_ok = (i % 2 == 0) and f in ("gpt", "function_call")
        if not (odd_ok or even_ok):
            pos_violations += 1
    fcs = [c for c in convs if c.get("from") == "function_call"]
    if fcs:
        with_tool += 1
        try:
            first_tool[json.loads(fcs[0]["value"])["name"]] += 1
        except Exception:
            pass
    else:
        no_tool_chat += 1
    sys = rec.get("system", "")
    if "用户长期记忆" in sys:
        mem_in_system += 1
    tools = rec.get("tools", "")
    try:
        tlist = json.loads(tools)
        if len(tlist) == 15:
            tools_count_ok += 1
    except Exception:
        pass

print(f"[INFO] bad json lines: {bad}")
print(f"[INFO] samples with >=1 function_call: {with_tool}")
print(f"[INFO] pure chat (no tool): {no_tool_chat}")
print(f"[INFO] position-rule violations: {pos_violations}")
print(f"[INFO] samples with memory block in system: {mem_in_system}")
print(f"[INFO] samples with exactly 15 tools: {tools_count_ok}")
print("[INFO] first-tool distribution:")
for name, n in first_tool.most_common():
    print(f"    {name:24s} {n}")
print(f"[INFO] total first-tool tagged: {sum(first_tool.values())}")
# 打印一条带工具的样本概览
for rec in samples:
    if any(c.get("from") == "function_call" for c in rec["conversations"]):
        print("\n[INFO] sample with tool (roles only):")
        print("  roles:", [c["from"] for c in rec["conversations"]])
        fc = next(c for c in rec["conversations"] if c["from"] == "function_call")
        print("  first call:", fc["value"][:120])
        break
print("[RESULT]", "OK" if bad == 0 and pos_violations == 0 else "HAS ISSUES")

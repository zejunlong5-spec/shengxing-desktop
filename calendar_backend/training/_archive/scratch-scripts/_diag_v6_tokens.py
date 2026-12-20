"""诊断 v6：按首工具类别统计 token 长度 + >1024 截断率。
用 Qwen tokenizer 对每条 system+tools+conversations 整体编码（与训练时一致）。"""
import json
from collections import defaultdict
from pathlib import Path
from transformers import AutoTokenizer

P = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v6.jsonl"
tok = AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)

def first_tool(row):
    for c in row["conversations"]:
        if c.get("from") == "function_call":
            try:
                return json.loads(c["value"])["name"]
            except Exception:
                return c["value"][:30]
    return "(no_tool)"

buckets = defaultdict(list)
for line in open(P, encoding="utf-8"):
    row = json.loads(line)
    # 模拟 LF 拼接：system + tools + 对话
    parts = [row.get("system", ""), row.get("tools", "")]
    for c in row["conversations"]:
        parts.append(c.get("value", ""))
    text = "\n".join(parts)
    n = len(tok.encode(text))
    buckets[first_tool(row)].append(n)

print(f"{'category':22s} {'count':>5s} {'p50':>6s} {'p90':>6s} {'max':>6s} {'%>1024':>7s}")
for cat in sorted(buckets, key=lambda k: -len(buckets[k])):
    arr = sorted(buckets[cat])
    n = len(arr)
    p50 = arr[n // 2]
    p90 = arr[int(n * 0.9)] if n > 1 else arr[0]
    over = sum(1 for x in arr if x > 1024)
    print(f"{cat:22s} {n:5d} {p50:6d} {p90:6d} {arr[-1]:6d} {over/n*100:6.0f}%")

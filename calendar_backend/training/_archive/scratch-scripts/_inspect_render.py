"""对比 Qwen 模板在 tools 无 parameters（训练）vs 空 parameters（推理注入）下的渲染差异。"""
import json
from pathlib import Path
from transformers import AutoTokenizer

MODEL = "D:/models/Qwen2.5-1.5B-Instruct"
HERE = Path(__file__).resolve().parent
row = json.loads(open(HERE/"data"/"shengxing_toolcall_v9.jsonl", encoding="utf-8").readline())
system = row["system"]
tools_no = json.loads(row["tools"])
tools_empty = json.loads(row["tools"])
for t in tools_empty:
    t["function"]["parameters"] = {"type": "object", "properties": {}}

tok = AutoTokenizer.from_pretrained(MODEL, trust_remote_code=True)
msgs = [{"role":"system","content":system},{"role":"user","content":"我家在哪来着"}]

def render(tools):
    try:
        return tok.apply_chat_template(msgs, tools=tools, tokenize=False, add_generation_prompt=True)
    except Exception as e:
        return f"ERR {e}"

a = render(tools_no); b = render(tools_empty)
ta = len(tok.encode(a)); tb = len(tok.encode(b))
print(f"无 parameters 渲染: {ta} tokens, {len(a)} chars")
print(f"空 parameters 渲染: {tb} tokens, {len(b)} chars")
print(f"差值: +{tb-ta} tokens")

# 找第一处差异
import difflib
al = a.splitlines(); bl = b.splitlines()
diff = list(difflib.unified_diff(al, bl, lineterm="", n=1))
print("\n=== 渲染差异（前 40 行 diff）===")
for line in diff[:40]:
    print(line[:300])

# 打印 tools 渲染片段（第一个工具附近）
i = a.find("get_current_time")
print("\n=== 训练渲染中 get_current_time 上下文 ===")
print(a[max(0,i-400):i+400])

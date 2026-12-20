"""审计 61 条金标在 v9 训练集中的覆盖与标签一致性。
- 用 ast 从 run_eval.py 提取 CASES，避免 import 副作用。
- 精确匹配 human 首句；统计 eval 句在训练中的比例、训练首工具 vs 金标。
"""
import ast, json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent

# 提取 CASES
tree = ast.parse((BACKEND / "run_eval.py").read_text(encoding="utf-8"))
CASES = None
for node in ast.walk(tree):
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id == "CASES":
                CASES = ast.literal_eval(node.value)
assert CASES, "CASES not found"

# 读 v9，建 human -> [首工具...]
rows = [json.loads(l) for l in open(HERE/"data"/"shengxing_toolcall_v9.jsonl", encoding="utf-8")]
def first_human(r):
    return next((c["value"] for c in r["conversations"] if c["from"]=="human"), "")
def first_tool(r):
    for c in r["conversations"]:
        if c["from"]=="function_call":
            try: return json.loads(c["value"]).get("name")
            except: return "?parse"
    return None

from collections import defaultdict
idx = defaultdict(list)
for r in rows:
    idx[first_human(r)].append(first_tool(r))

exact=0; consistent=0; mism=[]; missing=[]
for label, text, expect in CASES:
    if text in idx:
        exact += 1
        tools = idx[text]
        # 只要有一条训练行首工具==expect 就算一致（重复行可能标签冲突）
        if any(t == expect for t in tools):
            consistent += 1
        else:
            mism.append((label, text, expect, tools))
    else:
        missing.append((label, text, expect))

print(f"CASES={len(CASES)}  v9 rows={len(rows)}")
print(f"精确出现在训练集: {exact}/{len(CASES)} = {exact/len(CASES)*100:.1f}%")
print(f"  其中至少一条标签==金标: {consistent}/{exact}")
print(f"  训练标签与金标不符: {len(mism)}")
print(f"未出现在训练集: {len(missing)}")

print("\n=== 在训练里但标签不符（金标 -> 训练首工具）===")
for label, text, exp, tools in mism:
    print(f"  [{label:12s}] {text[:30]!r}  期望={exp} 训练={tools}")

print("\n=== 不在训练集的 eval 句 ===")
for label, text, exp in missing:
    print(f"  [{label:12s}] {text[:34]!r}  期望={exp}")

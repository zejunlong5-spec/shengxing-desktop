"""逐个列出 eval 句在 v9 中的所有训练行标签（含重复），暴露矛盾标签。"""
import ast, json
from pathlib import Path
from collections import defaultdict, Counter

HERE = Path(__file__).resolve().parent; BACKEND = HERE.parent
tree = ast.parse((BACKEND/"run_eval.py").read_text(encoding="utf-8"))
CASES = None
for node in ast.walk(tree):
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id == "CASES":
                CASES = ast.literal_eval(node.value)

rows = [json.loads(l) for l in open(HERE/"data"/"shengxing_toolcall_v9.jsonl", encoding="utf-8")]
def fh(r): return next((c["value"] for c in r["conversations"] if c["from"]=="human"), "")
def ft(r):
    for c in r["conversations"]:
        if c["from"]=="function_call":
            try: return json.loads(c["value"]).get("name")
            except: return "?parse"
    return None

idx = defaultdict(list)
for r in rows: idx[fh(r)].append(ft(r))

print("eval 句的训练标签分布（只列：重复/矛盾/与金标不符的）\n")
n_multi=0; n_conflict=0; n_wrong=0
for label, text, exp in CASES:
    tools = idx.get(text, [])
    cnt = Counter(tools)
    is_multi = len(tools) > 1
    is_conflict = len(set(tools)) > 1
    all_wrong = all(t != exp for t in tools)
    if is_multi: n_multi += 1
    if is_conflict: n_conflict += 1
    if all_wrong: n_wrong += 1
    if is_conflict or all_wrong:
        flag = "矛盾" if is_conflict else "全错"
        print(f"[{flag}] {label:12s} {text[:30]!r} 金标={exp} 训练={dict(cnt)}")

print(f"\n汇总: 有重复行的 eval 句 {n_multi}/61; 标签互相矛盾 {n_conflict}; 所有行都不符合金标 {n_wrong}")

# 全数据集：human 重复且首工具矛盾的组数
allconf=0
for h, ts in idx.items():
    if len(set(ts))>1: allconf+=1
print(f"全 v9: 不同 human 句子中，同句标签矛盾的共 {allconf} 组")

"""量化 v9 首轮路由样本的真实 token 长度（Qwen 模板），决定 cutoff 与 parameters 方案。"""
import json, statistics
from pathlib import Path
from transformers import AutoTokenizer

MODEL = "D:/models/Qwen2.5-1.5B-Instruct"
HERE = Path(__file__).resolve().parent
rows = [json.loads(l) for l in open(HERE/"data"/"shengxing_toolcall_v9.jsonl", encoding="utf-8")]
tok = AutoTokenizer.from_pretrained(MODEL, trust_remote_code=True)

def first_human(r): return next(c["value"] for c in r["conversations"] if c["from"]=="human")
def first_target(r):
    for c in r["conversations"]:
        if c["from"] in ("function_call","gpt"): return c
    return None

def tools_variant(r, mode):
    ts = json.loads(r["tools"])
    if mode=="empty":
        for t in ts: t["function"]["parameters"]={"type":"object","properties":{}}
    elif mode=="brace":
        for t in ts: t["function"]["parameters"]={}
    return ts

for mode in ("none","brace","empty"):
    prompt_lens=[]; target_lens=[]; totals=[]
    for r in rows:
        msgs=[{"role":"system","content":r["system"]},{"role":"user","content":first_human(r)}]
        try:
            p=tok.apply_chat_template(msgs, tools=tools_variant(r,mode), tokenize=True, add_generation_prompt=True)
        except Exception as e:
            print("render err", e); break
        tgt=first_target(r)
        t=len(tok.encode(tgt["value"]))+8 if tgt else 0
        prompt_lens.append(len(p)); target_lens.append(t); totals.append(len(p)+t)
    totals.sort(); n=len(totals)
    q=lambda a,p: a[min(len(a)-1,int(len(a)*p))]
    print(f"\n[{mode:5s}] prompt p50={statistics.median(prompt_lens):.0f} p95={q(sorted(prompt_lens),.95):.0f} | "
          f"target p50={statistics.median(target_lens):.0f} p95={q(sorted(target_lens),.95):.0f}")
    print(f"        total p50={q(totals,.5):.0f} p90={q(totals,.9):.0f} p95={q(totals,.95):.0f} max={totals[-1]} | "
          f">896={sum(x>896 for x in totals)}/{n} ({sum(x>896 for x in totals)/n*100:.1f}%)  "
          f">1024={sum(x>1024 for x in totals)}/{n}")

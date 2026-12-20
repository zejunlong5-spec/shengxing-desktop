"""校验 heldout 用例数量/格式，并确认与 v9/v10 训练 human 完全不重复。"""
import json
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
cases=json.load(open(HERE/"data"/"eval_heldout_v11.json",encoding="utf-8"))
assert len(cases)==61, len(cases)
texts=[c[1] for c in cases]
assert len(set(texts))==61, "heldout 内部有重复"
for c in cases:
    assert len(c)==3 and c[0] and c[1] and (c[2] is None or isinstance(c[2],str)), c

train=set()
for name in ("shengxing_toolcall_v9.jsonl","shengxing_toolcall_v10.jsonl"):
    for line in open(HERE/"data"/name,encoding="utf-8"):
        r=json.loads(line)
        train.add(r["conversations"][0]["value"])
overlap=[t for t in texts if t in train]
print(f"heldout={len(cases)}  与 v9/v10 训练精确重复={len(overlap)}")
for t in overlap: print("  OVERLAP:",t)
print("类别分布:", dict(Counter(c[0] for c in cases)))

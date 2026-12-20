import json, re
from collections import Counter
p = r"D:\timeplay\TimePlay\calendar_backend\training\data\shengxing_toolcall_v8.jsonl"

def first_human_and_fc(row):
    convs = row["conversations"]
    hu = next((c["value"] for c in convs if c["from"]=="human"), "")
    fc = next((c["value"] for c in convs if c["from"]=="function_call"), None)
    name = None
    if fc:
        try: name = json.loads(fc).get("name")
        except: name = "?parse"
    return hu, name

# 记忆类关键词（存 / 查）
STORE_KW = ["我家在","我住在","我常坐","我老婆","我老公","我孩子","我妈","我爸",
            "我的电话","我的手机","喜欢","偏好","记住","记一下","以后","我的生日","我叫"]
RECALL_KW = ["我家在哪","在哪来着","我记住的","我之前说的","我记的","查一下我","我的偏好","我存的","常坐的"]

n=0; cnt=Counter(); mis_store=[]; mis_recall=[]
with open(p, encoding="utf-8") as f:
    for i,line in enumerate(f,1):
        row=json.loads(line); hu,name=first_human_and_fc(row); n+=1
        cnt[name]+=1
        if any(k in hu for k in RECALL_KW) and name != "recall":
            mis_recall.append((i,hu[:25],name))
        elif any(k in hu for k in STORE_KW) and name not in ("remember",):
            # 排除明显该走别的工具的（定位类 set_location 也算合理但这里重点看记忆）
            mis_store.append((i,hu[:25],name))
print(f"总行数 {n}")
print("各工具首调用计数:", dict(cnt))
print(f"\n[疑似该 remember 但没标] {len(mis_store)} 条:")
for x in mis_store[:40]: print("  ", x)
print(f"\n[疑似该 recall 但没标] {len(mis_recall)} 条:")
for x in mis_recall[:40]: print("  ", x)

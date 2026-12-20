import json
p = r"D:\timeplay\TimePlay\calendar_backend\training\data\shengxing_toolcall_v8.jsonl"
# 打印正确 remember / recall 行的完整对话，作为重标模板
shown_r=0; shown_c=0
with open(p, encoding="utf-8") as f:
    for i,line in enumerate(f,1):
        row=json.loads(line)
        convs=row["conversations"]
        fc=next((c for c in convs if c["from"]=="function_call"), None)
        if not fc: continue
        try: name=json.loads(fc["value"]).get("name")
        except: continue
        if name=="remember" and shown_r<2:
            print(f"===== line {i} remember =====")
            for c in convs: print(f"  [{c['from']}] {c['value'][:200]}")
            shown_r+=1
        if name=="recall" and shown_c<2:
            print(f"===== line {i} recall =====")
            for c in convs: print(f"  [{c['from']}] {c['value'][:200]}")
            shown_c+=1
        if shown_r>=2 and shown_c>=2: break

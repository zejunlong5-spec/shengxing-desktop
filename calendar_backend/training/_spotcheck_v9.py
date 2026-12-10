import json
p = r"D:\timeplay\TimePlay\calendar_backend\training\data\shengxing_toolcall_v9.jsonl"
want = ["我家在哪来着","以后播报详细一点","我家在北京海淀区中关村","我记住的地址都有啥"]
with open(p, encoding="utf-8") as f:
    for line in f:
        row = json.loads(line)
        hu = next((c["value"] for c in row["conversations"] if c["from"]=="human"), "")
        if hu in want:
            print(f"===== {hu!r} =====")
            for c in row["conversations"]:
                print(f"  [{c['from']}] {c['value'][:170]}")
            want.remove(hu)
            if not want: break

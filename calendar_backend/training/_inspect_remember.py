import json
p = r"D:\timeplay\TimePlay\calendar_backend\training\data\shengxing_toolcall_v8.jsonl"
targets = ["我家在北京海淀区中关村","我常坐 G1 次高铁","我喜欢靠窗的座位",
           "我老婆叫小红","以后播报简洁一点","我家在哪来着",
           "我记住的常用车次","我之前说的偏好"]
with open(p, encoding="utf-8") as f:
    for i, line in enumerate(f, 1):
        row = json.loads(line)
        convs = row["conversations"]
        hu = next((c["value"] for c in convs if c["from"] == "human"), "")
        for t in targets:
            if t in hu:
                fc = next((c["value"] for c in convs if c["from"] == "function_call"), "(no fc)")
                print(f"line {i:3d} | human={hu[:30]!r}")
                print(f"        | fc   ={fc[:120]}")
                break

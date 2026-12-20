"""导出 v10 中 v10-80 剩余 13 个 miss 句子的训练 target 与重复次数。"""
import json
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
V10=HERE/"data"/"shengxing_toolcall_v10.jsonl"
misses = [
 "我想改一下昨天记的那个日程","删掉我那个牙医预约","北京到杭州高铁票还有吗",
 "查一下北京到上海的高铁","查一下北京到杭州的机票","帮我订一张明天上海飞广州的机票",
 "上海明天会下雨吗","杭州带不带伞","导航去天安门","怎么去光谷广场",
 "以后播报简洁一点","明天提醒我","讲个笑话",
]
rows=[json.loads(l) for l in open(V10,encoding="utf-8")]
def h(r): return r["conversations"][0]["value"]
def t(r):
    c=r["conversations"][1]
    if c["from"]=="function_call":
        try: return "FC "+json.dumps(json.loads(c["value"]),ensure_ascii=False)[:100]
        except: return "FC ?"
    return "GTP "+c["value"][:70]
for m in misses:
    hits=[t(r) for r in rows if h(r)==m]
    print(f"\n>>> {m}  (x{len(hits)})")
    for x,c in Counter(hits).items(): print(f"   x{c} {x}")

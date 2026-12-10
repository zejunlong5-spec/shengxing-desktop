"""按关键簇导出 v9 的 human -> 首工具，找近义句标签矛盾。"""
import json, re
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent
rows = [json.loads(l) for l in open(HERE/"data"/"shengxing_toolcall_v9.jsonl", encoding="utf-8")]
def fh(r): return next((c["value"] for c in r["conversations"] if c["from"]=="human"), "")
def ft(r):
    for c in r["conversations"]:
        if c["from"]=="function_call":
            try: return json.loads(c["value"]).get("name")
            except: return "?parse"
    return "(none)"

REL = re.compile(r"(明天|后天|大后天|下周|下周一|下周二|下周三|下周四|下周五|下周六|下周日|昨天|今天|今晚|周[一二三四五六日]|\d{1,2}月\d{1,2}|\d{1,2}号)")
clusters = {
 "A 天气+相对时间": lambda h: ("天气" in h or "下雨" in h or "多少度" in h or "冷不冷" in h or "带不带伞" in h) and REL.search(h),
 "B 火车/机票+相对时间": lambda h: ("火车" in h or "高铁" in h or "动车" in h or "城际" in h or "机票" in h or "航班" in h) and REL.search(h) and "动态" not in h and "准点" not in h,
 "C 改/删/取消+相对": lambda h: ("改到" in h or "改一下" in h or "删掉" in h or "删除" in h or "取消" in h) and REL.search(h),
 "D 记一下/记住": lambda h: ("记一下" in h or "记住" in h or "帮我记" in h or "记着" in h),
 "E 查票无日期": lambda h: ("火车" in h or "高铁" in h or "动车" in h or "机票" in h or "航班" in h) and not REL.search(h) and "动态" not in h and "准点" not in h,
}
out=[]
for name, fn in clusters.items():
    items=[(fh(r), ft(r)) for r in rows if fn(fh(r))]
    cnt=Counter(t for _,t in items)
    out.append(f"\n########## {name}: {len(items)} 条  工具分布={dict(cnt)}")
    for h,t in items:
        out.append(f"  {t:20s} | {h[:46]}")
text="\n".join(out)
(HERE/"cluster_dump.txt").write_text(text, encoding="utf-8")
print(f"wrote cluster_dump.txt ({len(text)} chars)")
for name, fn in clusters.items():
    items=[(fh(r), ft(r)) for r in rows if fn(fh(r))]
    print(name, len(items), dict(Counter(t for _,t in items)))

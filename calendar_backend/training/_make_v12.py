"""_make_v12.py —— 在 v11（695 行）基础上做「反稀释定向增广」。

v11 与 v10 精确平局：修好了导航/天气/缺日期查票/笑话，但丢了被稀释的稀有类。
v12 不碰 v11 已修好的部分，只补强 v11 回归的 6 类（全部用不同于 heldout 的措辞）：
  A. query_flight_status：航班号 + 状态/动态/到哪/准点/延误 → qfs，含「今天+航班」反例
  B. get_location：获取/看看/查定位类措辞 → get_location（v11 误触 gct）
  C. 带相对日期的订票指令 → get_current_time（v11 变保守不调工具）
  D. remember 短偏好句（简洁/简短/别太长）
  E. 「导航到/去 X」「怎么去 X」→ navigate_to
  F. 按标题删日程（无相对日期）→ query_events
对 A/B 过采样 3x，防再次被稀释。system/tools 完全沿用 v11（问题在数据平衡不在规则）。
"""
from __future__ import annotations
import json, statistics
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
DATA=HERE/"data"
V11=DATA/"shengxing_toolcall_v11.jsonl"
V12=DATA/"shengxing_toolcall_v12.jsonl"
HELDOUT=DATA/"eval_heldout_v11.json"

rows=[json.loads(l) for l in open(V11,encoding="utf-8") if l.strip()]
SYSTEM=rows[0]["system"]; TOOLS_STR=rows[0]["tools"]

def fc(name,args=None): return json.dumps({"name":name,"arguments":args or {}},ensure_ascii=False)
def rh(r): return r["conversations"][0]["value"]
def rtool(r):
    c=r["conversations"][1]
    if c["from"]=="function_call":
        try: return json.loads(c["value"]).get("name")
        except: return "?"
    return None

existing={}
for r in rows: existing.setdefault(rh(r),set()).add(rtool(r))
heldout={c[1] for c in json.load(open(HELDOUT,encoding="utf-8"))}

new=[]  # (text, tool, args_or_None, mult, group)
def add(text,tool,args=None,mult=1,group=""):
    new.append((text,tool,args,mult,group))

# ── A. query_flight_status：占比从 v11 的 1.7% 提到 ~9%，不主导（1x 不同句式）──
flights=["CA1234","MU5101","CZ3101","CA981","MU5102","3U8882","HU7601","MF8101"]
patterns=["{f} 现在到哪了","{f} 飞到哪了","查一下 {f} 航班状态","{f} 航班动态帮我查下",
          "{f} 准点吗","{f} 有没有延误","今天的 {f} 准点吗","{f} 落地了吗"]
seen=set()
for f in flights:
    for p in patterns:
        t=p.format(f=f)
        if t in seen: continue
        seen.add(t)
        add(t,"query_flight_status",{"flight":f.split()[0] if " " in f else f},1,"qfs")

# ── B. get_location（过采样 2x）──
for t in ["获取一下我的位置","看看我现在的定位","查一下我的定位","我现在位置是哪",
          "获取定位","看下我在哪","定位一下当前位置","查下我的坐标",
          "我此刻在哪里","获取我的当前位置","看看我人在哪","定位我现在的位置"]:
    add(t,"get_location",{},2,"getloc")

# ── C. 带相对日期订票 → gct ──
for t in ["帮我订一张大后天广州飞成都的机票","有没有周五北京到上海的机票",
          "帮我订明天深圳到杭州的机票","看下后天武汉飞西安的机票",
          "有没有下周一成都到北京的航班","订一张下周六杭州飞广州的机票",
          "帮我查下明天上海到深圳的机票","大后天北京飞昆明的机票帮我订一张",
          "有没有周四南京到厦门的航班","订下周二重庆到上海的机票"]:
    add(t,"get_current_time",{},2,"book_date")

# ── D. remember 短偏好 ──
for t in ["以后说话简洁些","回答尽量简短","回复别太长","以后播报简洁一点",
          "说话短一点就行","以后回答不要太啰嗦","回复精炼一点","以后话少点"]:
    add(t,"remember",{"category":"preference","key":"回复风格","value":t},2,"remember_style")

# ── E. 导航到/去/怎么去 X → navigate_to ──
for t,dest in [("导航到北京南站","北京南站"),("导航去白云机场","白云机场"),
               ("怎么去欢乐谷","欢乐谷"),("导航到黄鹤楼","黄鹤楼"),
               ("去浦东机场怎么走","浦东机场"),("导航到深圳北站","深圳北站"),
               ("导航去天府机场","天府机场"),("怎么去野生动物园","野生动物园"),
               ("导航到虹桥火车站","虹桥火车站"),("去海底世界怎么走","海底世界")]:
    add(t,"navigate_to",{"destination":dest},2,"nav_to")

# ── F. 按标题删日程（无相对日期）→ query_events ──
for title in ["看牙的预约","体检预约","理发预约","下周的健身课","部门聚餐","产品评审会"]:
    add(f"把那个{title}取消掉","query_events",{"keyword":title},1,"del_title")
    add(f"删掉我的{title}","query_events",{"keyword":title},1,"del_title")

# ── 合入：heldout/重复/冲突排重 ──
accepted=[]; sk_dup=[]; sk_conf=[]; sk_ho=[]
for text,tool,args,mult,group in new:
    if text in heldout: sk_ho.append(text); continue
    labs=existing.get(text)
    if labs is not None:
        if tool in labs: sk_dup.append(text); continue
        sk_conf.append((text,tool,labs)); continue
    existing.setdefault(text,set()).add(tool)
    accepted.append((text,tool,args,mult,group))

def make_row(h,kind,value):
    return {"conversations":[{"from":"human","value":h},{"from":kind,"value":value}],
            "system":SYSTEM,"tools":TOOLS_STR}

out=list(rows)  # 完整保留 v11
for text,tool,args,mult,group in accepted:
    if tool:
        val=fc(tool,args)
    else:
        val="好的。"
    for _ in range(mult):
        out.append(make_row(text,"function_call" if tool else "gpt",val))

with open(V12,"w",encoding="utf-8") as f:
    for r in out: f.write(json.dumps(r,ensure_ascii=False)+"\n")

print(f"v11 rows={len(rows)}  新增候选={len(new)} 接受={len(accepted)}  重复={len(sk_dup)} 冲突={len(sk_conf)} heldout={len(sk_ho)}  v12 total={len(out)}")
for x in sk_conf[:20]: print("  CONFLICT",x)
if sk_ho: print("  HOLDOUT 排重:",sk_ho)
print("新增分组:",dict(Counter(g for *_,g in accepted)))
print("全量标签分布:",dict(Counter(rtool(r) or "(none)" for r in out)))

try:
    from transformers import AutoTokenizer
    tok=AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct",trust_remote_code=True)
    tools=json.loads(TOOLS_STR); lens=[]
    for r in out:
        msgs=[{"role":"system","content":SYSTEM},{"role":"user","content":rh(r)}]
        enc=tok.apply_chat_template(msgs,tools=tools,tokenize=True,add_generation_prompt=True)
        ids=enc["input_ids"] if hasattr(enc,"keys") and "input_ids" in enc else enc
        lens.append(len(ids))
    lens.sort(); n=len(lens); q=lambda p:lens[min(n-1,int(n*p))]
    print(f"prompt tokens p50={statistics.median(lens):.0f} p95={q(.95):.0f} max={lens[-1]} >896={sum(x>896 for x in lens)}")
except Exception as e:
    print("token stats skipped:",e)

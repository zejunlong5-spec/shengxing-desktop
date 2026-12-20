"""_make_v11.py —— 在 v10 首轮路由数据上做「边界多样化增广」。

目标：修复 v10-80 在原 61 与 heldout 61 上共同暴露的 5 类错误：
  1) 有相对日期+完整行程 → gct（火车/机票措辞泛化，勿直调 query_flights）
  2) 无日期/缺起终点的查票 → 追问 None（不要直接查）
  3) 天气：未来日期→gct；今天/现在/无日期的带伞穿衣→query_weather；缺城市→追问
  4) 导航（带我去/到X怎么走）→navigate_to；附近→search_poi；缺目的地→追问
  5) 改删日程：相对日期→gct；无日期但有标题→query_events
  6) remember 家人/常坐/偏好；recall 多样问法；闲聊/不完整提醒 → None，压住 gct 过触发

所有新增话术与 eval_heldout_v11.json 精确排重；同 human 不同标签会跳过并告警。
v11 system 明确「信息不全追问优先于相对时间 gct」。
"""
from __future__ import annotations
import json, re, statistics
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
DATA=HERE/"data"
V10=DATA/"shengxing_toolcall_v10.jsonl"
V11=DATA/"shengxing_toolcall_v11.jsonl"
HELDOUT=DATA/"eval_heldout_v11.json"

ref=json.loads(open(V10,encoding="utf-8").readline())
SYSTEM=ref["system"]; TOOLS_STR=ref["tools"]

# 规则微调：槽位不全时追问优先；补充带伞/穿衣天气判别
OLD1="1.含相对时间（明天/后天/下周/周X等）建查改删日程或查票→先get_current_time；但问今天/现在的天气或航班动态→直接query_weather/query_flight_status。"
NEW1=("1.信息齐全且含相对时间（明天/后天/下周/周X等）建查改删日程或查票→先get_current_time；"
      "但今天/现在的天气、无日期的冷热/带伞/穿衣、航班动态→直接query_weather/query_flight_status。")
OLD3="3.信息不全先追问、不调工具：查票缺日期或起终点、天气缺城市、只说明天提醒我/查下天气/导航。"
NEW3=("3.信息不全先追问、不调工具（优先于第1条）：查票缺日期或起终点、天气缺城市、"
      "提醒缺事项或时间、导航缺目的地，如明天提醒我/查下天气/导航。")
assert OLD1 in SYSTEM and OLD3 in SYSTEM
SYSTEM=SYSTEM.replace(OLD1,NEW1).replace(OLD3,NEW3)
# 基座能力清单与 tools 描述重复，压缩以留足 target 空间（避免 cutoff 裁到 user）
_marker="\n【路由铁律】"
assert _marker in SYSTEM
SYSTEM=("你是声行助手小伴，用简洁中文语音交流。查信息或执行操作时调工具，"
        "缺参数先追问，闲聊直接答。"+SYSTEM[SYSTEM.index(_marker):])

def fc(name,args=None): return json.dumps({"name":name,"arguments":args or {}},ensure_ascii=False)

rows=[json.loads(l) for l in open(V10,encoding="utf-8") if l.strip()]
def rh(r): return r["conversations"][0]["value"]
def rtool(r):
    c=r["conversations"][1]
    if c["from"]=="function_call":
        try: return json.loads(c["value"]).get("name")
        except: return "?"
    return None

# 已有 human -> 标签集合（None 表示 gpt/无工具）
existing={}
for r in rows: existing.setdefault(rh(r),set()).add(rtool(r))

heldout={c[1] for c in json.load(open(HELDOUT,encoding="utf-8"))}

new=[]  # (text, tool_or_None, target, mult, group)
def add(text,tool,args=None,mult=1,group=""):
    target=fc(tool,args) if tool else None
    new.append((text,tool,target,mult,group))

CLARIFY_DATE="你想哪天出发？告诉我日期，我帮你查。"
CLARIFY_SLOT="出发地、目的地和日期告诉我，我才能帮你查。"
CLARIFY_WEATHER="你想查哪个城市的天气？"
CLARIFY_NAV="你想导航去哪里？告诉我目的地。"
CLARIFY_REMIND="你想提醒我做什么、几点提醒？"

# ── 1. 相对日期 + 完整行程 → gct ──
routes=[("北京","上海"),("广州","武汉"),("深圳","长沙"),("杭州","南京"),("成都","重庆"),
        ("西安","郑州"),("南京","苏州"),("武汉","南昌"),("天津","济南"),("厦门","福州")]
dates=["明天","后天","下周一","下周三","周五","大后天","下周六","周四"]
modes=[("高铁","火车"),("动车","火车"),("火车票","火车"),("机票","飞机"),("航班","飞机")]
i=0
for (a,b) in routes:
    for _ in range(2):
        d=dates[i%len(dates)]; word,kind=modes[i%len(modes)]; i+=1
        if kind=="火车":
            t=f"帮我查{d}{a}到{b}的{word}"
        else:
            t=f"查一下{d}{a}飞{b}的{word}"
        add(t,"get_current_time",{},1,"date_transport")
for t in ["明早的高铁票帮我看看，北京南到上海虹桥",
          "后天武汉到北京西的动车还有吗",
          "下周五广州南到深圳北的城际列车",
          "明天上海浦东飞广州白云的机票",
          "大后天成都天府到北京首都的航班",
          "下周一杭州东到南京南的高铁"]:
    add(t,"get_current_time",{},1,"date_transport")

# ── 2. 无日期但起止齐全 → 追问日期 ──
for a,b in routes[:8]:
    add(f"{a}到{b}的高铁票还有吗",None,None,2,"nodate_transport")
for a,b in routes[2:9]:
    add(f"查一下{a}到{b}的机票",None,None,2,"nodate_transport")
for t in ["北京到上海的动车票帮我看下","广州飞杭州的航班有吗","深圳到武汉的火车票查询"]:
    add(t,None,None,2,"nodate_transport")

# ── 3. 缺起终点/缺关键槽 → 追问（即使有日期）──
for t in ["帮我查下明天的火车票","后天的高铁票还有吗","查一下下周一的机票",
          "我想买明天的火车票","帮我看看周六的航班","查张动车票"]:
    add(t,None,None,2,"missing_transport_slots")

# ── 4. 天气 ──
for c in ["北京","上海","广州","深圳","杭州","成都","武汉","南京","西安","重庆"]:
    add(f"{c}明天会下雨吗","get_current_time",{},1,"weather_future")
for c in ["北京","上海","深圳","广州","杭州","成都"]:
    add(f"{c}今天天气怎么样","query_weather",{"city":c},1,"weather_today")
for c in ["武汉","南京","西安","重庆","苏州","长沙"]:
    add(f"{c}现在冷不冷","query_weather",{"city":c},1,"weather_now")
for c in ["北京","上海","广州","深圳","杭州","成都","武汉","南京"]:
    add(f"{c}出门要带伞吗","query_weather",{"city":c},2,"weather_umbrella")
for c in ["北京","杭州","成都","武汉"]:
    add(f"{c}明天需要带伞吗","get_current_time",{},1,"weather_future")
for t in ["查下天气怎么样","今天天气如何","外面天气怎么样","帮我看看天气","明天下雨吗"]:
    add(t,None,None,2,"weather_nocity")

# ── 5. 导航 / 周边 / 定位 ──
for dest in ["上海外滩","广州塔","深圳北站","杭州西湖","成都太古里","武汉光谷广场",
             "南京夫子庙","西安钟楼","重庆解放碑","北京南站"]:
    add(f"带我去{dest}","navigate_to",{"destination":dest},2,"nav_take")
for dest in ["苏州园林","长沙橘子洲","厦门鼓浪屿","青岛栈桥","天津之眼"]:
    add(f"到{dest}怎么走","navigate_to",{"destination":dest},2,"nav_how")
for t,dest in [("导航到天安门","天安门"),("帮我导航去火车站","火车站"),
               ("带我去最近的地铁站","最近的地铁站"),("开车去机场怎么走","机场")]:
    add(t,"navigate_to",{"destination":dest},1,"nav_misc")
for kw in ["厕所","加油站","医院","药店","餐厅","停车场","地铁站","公园"]:
    add(f"附近哪里有{kw}","search_poi",{"keyword":kw},1,"poi_nearby")
for t in ["导航一下","我要导航","帮我导航","怎么去啊"]:
    add(t,None,None,2,"nav_missing_dest")
for t in ["我在哪儿","现在定位到哪里了","帮我看看我的位置"]:
    add(t,"get_location",{},1,"get_location")

# ── 6. set_location ──
for addr in ["光谷步行街","天河机场T3航站楼","北京南站北广场","深圳北站东广场",
             "杭州东站西进站口","上海虹桥火车站P9停车场"]:
    add(f"我现在在{addr}","set_location",{"address":addr},1,"set_location")
for addr in ["广州塔","成都春熙路","南京新街口"]:
    add(f"定位不准，我其实在{addr}","set_location",{"address":addr},1,"set_location")

# ── 7. 改/删日程 ──
for t in ["把明天的周会改到下午四点","取消后天的牙科预约","把下周三的汇报改到上午十点",
          "昨天创建的那条日程帮我改一下","删掉前天加的那个提醒","取消下周五的出差安排"]:
    add(t,"get_current_time",{},1,"mod_relative")
for title in ["牙医预约","产品评审会","健身课","部门周会","生日聚餐"]:
    add(f"把我那个{title}删掉","query_events",{"keyword":title},1,"delete_by_title")
for t in ["把那个日程删了","我要修改一条日程","删掉刚才那条提醒"]:
    add(t,None,None,1,"mod_vague")

# ── 8. remember ──
facts=[("女儿","我女儿叫小花，今年五岁","person"),
       ("儿子","我儿子在育才小学读三年级","person"),
       ("老婆","我老婆的电话是13900001111","person"),
       ("家","我家住在武昌区中南路","location"),
       ("公司","我公司在南山区科技园","location"),
       ("常用车次","我经常坐G2次高铁","route"),
       ("常用航班","我常飞MU5102这个航班","route"),
       ("座位偏好","我喜欢靠过道的座位","preference"),
       ("饮食偏好","我不吃香菜","preference"),
       ("播报风格","以后回复简短一点","preference"),
       ("播报风格","以后说话详细一些","preference")]
for key,text,cat in facts:
    add(text,"remember",{"category":cat,"key":key,"value":text},2,"remember_fact")
for t in ["记住我对花生过敏","帮我记一下我的邮箱是abc@example.com","我的生日是5月20日",
          "我平时上班坐地铁","我习惯早上七点起床"]:
    add(t,"remember",{"key":"用户信息","value":t},1,"remember_misc")

# ── 9. recall ──
for t in ["我之前存的常用车次是什么","我记下的家人电话有哪些","我之前说过不吃什么",
          "我的公司地址你还记得吗","我常坐的航班是哪一趟","我让你记住的偏好是什么",
          "查一下我存的家庭地址","我之前提到的过敏信息","我记过哪些人的电话"]:
    add(t,"recall",{"query":t},2,"recall_diverse")

# ── 10. 不完整提醒 / 闲聊 → None，压 gct 过触发 ──
for t in ["明天提醒我","后天提醒我一下","下周提醒我","明天下午提醒我","提醒我一下"]:
    add(t,None,None,3,"incomplete_reminder")
for t in ["讲个笑话","讲个故事","唱首歌","你好","嗨","你是谁","你叫什么","今天心情不好",
          "陪我聊聊天","你会做什么","谢谢你","再见"]:
    add(t,None,None,1,"chat")

# ── 合入：冲突/heldout 排重 ──
accepted=[]; skipped_conflict=[]; skipped_dup=[]; skipped_heldout=[]
for text,tool,target,mult,group in new:
    if text in heldout:
        skipped_heldout.append(text); continue
    labs=existing.get(text)
    if labs is not None:
        if tool in labs:
            skipped_dup.append(text); continue
        skipped_conflict.append((text,tool,labs)); continue
    existing.setdefault(text,set()).add(tool)
    accepted.append((text,tool,target,mult,group))

# ── 长 gpt 回复截短（避免 target 过长导致 source 被裁）──
SHORT_JOKE="好呀，我给你讲一个。"
def normalize_gpt(r):
    c=r["conversations"][1]
    if c["from"]!="gpt": return
    s=c["value"]
    if len(s)<=90: return
    if any(k in rh(r) for k in ("笑话","故事","歌")):
        c["value"]=SHORT_JOKE
    else:
        first=re.split(r"(?<=[。！？!?])",s)[0]
        c["value"]=(first[:88]+"。") if first else "好的。"
for r in rows: normalize_gpt(r)

def make_row(h,target_kind,value):
    return {"conversations":[{"from":"human","value":h},
                             {"from":target_kind,"value":value}],
            "system":SYSTEM,"tools":TOOLS_STR}

out=[]
for r in rows:
    r=dict(r); r["system"]=SYSTEM; out.append(r)
for text,tool,target,mult,group in accepted:
    kind="function_call" if tool else "gpt"
    value=target if tool else {
        "nodate_transport":CLARIFY_DATE,"missing_transport_slots":CLARIFY_SLOT,
        "weather_nocity":CLARIFY_WEATHER,"nav_missing_dest":CLARIFY_NAV,
        "incomplete_reminder":CLARIFY_REMIND,"mod_vague":"你想修改或删除哪一条日程？告诉我标题或时间。",
    }.get(group, "好的。")
    for _ in range(mult): out.append(make_row(text,kind,value))

with open(V11,"w",encoding="utf-8") as f:
    for r in out: f.write(json.dumps(r,ensure_ascii=False)+"\n")

print(f"v10 rows={len(rows)}  新增候选={len(new)} 接受={len(accepted)}  v11 total={len(out)}")
print(f"跳过：重复={len(skipped_dup)} 冲突={len(skipped_conflict)} heldout={len(skipped_heldout)}")
for x in skipped_conflict[:20]: print("  CONFLICT",x)
if skipped_heldout: print("  HOLDOUT 排重:",skipped_heldout)
print("新增分组:",dict(Counter(g for *_,g in accepted)))
print("全量标签分布:",dict(Counter(rtool(r) or "(none)" for r in out)))

# token 长度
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

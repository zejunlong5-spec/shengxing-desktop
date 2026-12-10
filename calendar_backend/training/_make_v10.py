"""_make_v10.py —— 首轮路由专用 SFT。

设计依据（2026-12-10 审计）：
- 61 条金标 100% 在 v9 训练集中，59/61 标签与金标一致；问题不是覆盖，而是
  完整多轮轨迹（observation+长回复）稀释了首轮路由信号，且长 source 被 [:len]
  从尾部砍掉用户话术。
- v10 每条只保留：system + tools + human + 首个 target（function_call；无工具则 gpt）。
  训练结构与「首轮 user→tool」评测/线上路由完全对齐，序列短、不截断。
- 修正残留冲突标签；补 recall 多样问法与事件「记一下」边界反例；重平衡。
- tools 统一 parameters={}，与推理注入完全一致（LF protocol 要求 dict，{} 合法且最短）。
"""
from __future__ import annotations
import json, re, statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
V9 = HERE/"data"/"shengxing_toolcall_v9.jsonl"
V10 = HERE/"data"/"shengxing_toolcall_v10.jsonl"

COMPACT_BASE = (
    "你是「声行」助手小伴，用简洁中文语音交流。能力：日程、火车/机票、航班动态、天气、定位、周边、导航、记忆。"
    "需真实信息或执行操作时调工具；信息不全先追问；纯聊天直接答，不硬调工具。"
)
RULES = (
    "\n【路由铁律】\n"
    "1.含相对时间（明天/后天/下周/周X等）建查改删日程或查票→先get_current_time；"
    "但问今天/现在的天气或航班动态→直接query_weather/query_flight_status。\n"
    "2.改删日程：含相对时间先get_current_time，再query_events；没说清哪条先追问，别猜id。\n"
    "3.信息不全先追问、不调工具：查票缺日期或起终点、天气缺城市、只说明天提醒我/查下天气/导航。\n"
    "4.附近/周边/怎么去→search_poi或navigate_to；只有问我在哪→get_location。\n"
    "5.说我在XX/定位不准其实在XX→set_location。\n"
    "6.陈述长期事实（我家在/我常坐/我喜欢/我老婆/以后播报）→remember；"
    "问已记住的信息（我家在哪/我记住的X/我之前说的）→recall，勿调remember或get_location。"
)

TOOL_NAMES = ["get_current_time","create_event","query_events","update_event","delete_event",
              "query_trains","query_flights","query_flight_status","query_weather","get_location",
              "search_poi","navigate_to","set_location","remember","recall"]
DESC = {"get_current_time":"时间","create_event":"建日程","query_events":"查日程","update_event":"改日程",
        "delete_event":"删日程","query_trains":"查火车","query_flights":"查机票","query_flight_status":"航班动态",
        "query_weather":"查天气","get_location":"定位","search_poi":"搜周边","navigate_to":"导航",
        "set_location":"校正位置","remember":"记忆","recall":"查记忆"}
TOOLS = [{"type":"function","function":{"name":n,"description":DESC[n],"parameters":{}}} for n in TOOL_NAMES]
TOOLS_STR = json.dumps(TOOLS, ensure_ascii=False)
SYSTEM = COMPACT_BASE + RULES

CITIES = ["北京","上海","深圳","广州","杭州","成都","南京","武汉","西安","重庆","昆明","三亚","厦门","苏州",
          "天津","长沙","郑州","青岛","哈尔滨","拉萨","乌鲁木齐","合肥","福州","济南","沈阳","大连","宁波",
          "无锡","南昌","贵阳","南宁","海口","太原","石家庄","长春","兰州","呼和浩特","银川","西宁"]
WEATHER_RE = re.compile(r"(天气|下雨|下雪|多少度|气温|冷不冷|热不热|带不带伞|穿什么)")
DATE_RE = re.compile(r"(\d{1,2}月\d{1,2}|\d{1,2}号|周[一二三四五六日天末]|大?后天|前天|昨天|今天|明天|"
                     r"早上|上午|中午|下午|晚上|今晚|\d{1,2}点)")
EVENT_RE = re.compile(r"(会议|开会|饭局|电影|跑步|瑜伽|体检|课|约会|预约|聚餐|生日趴|提醒|日程|安排|吃药)")

def first_human(r):
    return next((c["value"] for c in r["conversations"] if c["from"]=="human"), "")

def first_target(r):
    """返回 (kind, value)：首个 function_call 或首个 gpt。"""
    for c in r["conversations"]:
        if c["from"] == "function_call":
            return "fc", c["value"]
        if c["from"] == "gpt":
            return "gpt", c["value"]
    return None, None

def tool_of(fc_value):
    if not fc_value: return None
    try: return json.loads(fc_value).get("name")
    except Exception: return "?parse"

def fc(name, args=None):
    return json.dumps({"name":name,"arguments":args or {}}, ensure_ascii=False)

# 明确的 recall 查询（即使没有疑问词）
def looks_recall_query(t):
    memory_ref = ("记住的" in t or "我记的" in t or "之前说" in t or "之前提" in t or
                  "让你记" in t or "我存的" in t or "记下的" in t)
    query_verb = ("查" in t or "找" in t or "是什么" in t or "在哪" in t or "多少" in t or
                  "哪些" in t or "有啥" in t or "有没有" in t or "吗" in t or "来着" in t)
    return memory_ref and query_verb

def is_no_city_weather(t):
    return bool(WEATHER_RE.search(t)) and not any(c in t for c in CITIES) and \
           not any(k in t for k in ("这边","这里","当前位置","我这","本地"))

CLARIFY_WEATHER = "你想查哪个城市的天气？告诉我城市名，我帮你查。"

def main():
    rows = [json.loads(l) for l in open(V9, encoding="utf-8") if l.strip()]
    base = []   # (human, kind, target, tool)
    overrides = []
    for r in rows:
        h = first_human(r)
        kind, val = first_target(r)
        tool = tool_of(val) if kind=="fc" else None
        old = tool

        # ── 标签修正 ──
        # 1) 记忆查询漏标（无疑问词但有「查...记住的」）
        if looks_recall_query(h) and tool != "recall":
            kind, val, tool = "fc", fc("recall", {"query": h}), "recall"
            overrides.append((h, old, "recall", "recall-query"))
        # 2) 无城市天气 → 追问（None）。仅当原本要调 query_weather 时改，避免误伤闲聊。
        elif is_no_city_weather(h) and tool == "query_weather":
            kind, val, tool = "gpt", CLARIFY_WEATHER, None
            overrides.append((h, old, None, "weather-no-city"))
        # 3) 事件「记一下」被标 none/remember，但有明确日期时间+事件 → gct
        elif ("记一下" in h or "帮我记" in h or "记着" in h) and "每周" not in h \
             and DATE_RE.search(h) and EVENT_RE.search(h) and tool in (None, "remember"):
            kind, val, tool = "fc", fc("get_current_time"), "get_current_time"
            overrides.append((h, old, "get_current_time", "event-jixia"))

        if kind is None:
            continue
        base.append((h, kind, val, tool))

    # ── 去重（同 human+target 只留一份；审计已确认无同句冲突）──
    seen=set(); uniq=[]
    for h,k,v,t in base:
        key=(h,v)
        if key in seen: continue
        seen.add(key); uniq.append((h,k,v,t))

    # ── 新增边界/多样化样本（仅首轮 target）──
    extra=[]
    # 事件「记一下」→ gct（压住 remember 过触发）
    event_jixia = [
        "明天下午3点开会，帮我记一下", "周五晚上7点饭局记一下", "后天上午10点体检，记一下",
        "下周一中午12点聚餐帮我记一下", "周六下午2点看电影，记一下", "提醒我明天早上8点吃药",
        "大后天晚上7点有个饭局，记一下", "记一下周末上午9点去跑步",
    ]
    for t in event_jixia:
        extra.append((t,"fc",fc("get_current_time"),"get_current_time",2))
    # 多样化 recall 问法 → recall
    recall_phrases = [
        "我之前存的地址是什么", "我让你记的我老婆电话多少", "我常坐的车次是哪趟来着",
        "我有什么忌口的东西", "我公司地址你还记得吗", "我女儿在哪上学",
        "我的邮箱是多少来着", "我平时怎么上班", "我对什么过敏",
        "我常用的航班号是什么", "查一下我记下的家人电话", "我之前说的通勤方式是什么",
    ]
    for t in recall_phrases:
        extra.append((t,"fc",fc("recall",{"query":t}),"recall",2))

    # ── 重平衡倍数：remember×2、recall×3；其余×1 ──
    out=[]
    def emit(h,k,v):
        convs=[{"from":"human","value":h}]
        convs.append({"from":("function_call" if k=="fc" else "gpt"),"value":v})
        out.append({"conversations":convs,"system":SYSTEM,"tools":TOOLS_STR})

    mult = {"remember":2, "recall":3}
    for h,k,v,t in uniq:
        m = mult.get(t,1)
        for _ in range(m): emit(h,k,v)
    for h,k,v,t,m in extra:
        for _ in range(m): emit(h,k,v)

    # ── 结构校验：human 开头 + 恰好一个 target（fc/gpt），system/tools 齐全 ──
    bad=0
    for r in out:
        cs=r["conversations"]
        if (len(cs)!=2 or cs[0]["from"]!="human" or cs[1]["from"] not in ("function_call","gpt")
                or not r.get("system") or not r.get("tools")):
            bad+=1
    if bad:
        raise SystemExit(f"结构校验失败 {bad} 条，终止写出")
    for r in out[:1]:
        assert json.loads(r["tools"])[0]["function"]["parameters"] == {}
    print(f"结构校验通过：{len(out)} 条均为 2 轮，parameters={{}}")

    with open(V10,"w",encoding="utf-8") as f:
        for r in out: f.write(json.dumps(r,ensure_ascii=False)+"\n")

    # ── 统计 ──
    cnt=Counter()
    for h,k,v,t in uniq: cnt[t if k=="fc" else "(none)"]+=1
    print(f"v9 rows={len(rows)}  首轮去重后={len(uniq)}  v10 写出={len(out)}")
    print("去重后首轮标签分布:", dict(cnt.most_common()))
    print(f"\n覆盖修正 {len(overrides)} 条:")
    for h,a,b,why in overrides:
        print(f"  [{why:14s}] {h[:34]!r} {a} -> {b}")
    print(f"\n新增样本 {len(extra)} 条（各 ×2）：event-gct {len(event_jixia)}，recall {len(recall_phrases)}")

    # token 长度（用 Qwen 模板 + {} 参数）
    try:
        from transformers import AutoTokenizer
        tok=AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
        lens=[]
        for r in out:
            msgs=[{"role":"system","content":r["system"]},{"role":"user","content":first_human(r)}]
            enc=tok.apply_chat_template(msgs, tools=TOOLS, tokenize=True, add_generation_prompt=True)
            ids = enc["input_ids"] if hasattr(enc, "keys") and "input_ids" in enc else enc
            lens.append(len(ids))
        lens.sort(); n=len(lens); q=lambda p:lens[min(n-1,int(n*p))]
        print(f"\nprompt tokens: p50={statistics.median(lens):.0f} p95={q(.95):.0f} max={lens[-1]} "
              f">896={sum(x>896 for x in lens)} >1024={sum(x>1024 for x in lens)}")
    except Exception as e:
        print("token stats skipped:", e)

if __name__=="__main__":
    main()

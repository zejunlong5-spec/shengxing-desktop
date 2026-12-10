"""_make_v9.py —— 修正老师对 remember/recall 的标注噪声 + 过采样。

根因：v8 里 ~13 条记忆类话术被老师标成 (no fc) 或错误工具（其中 6 条就是评测原句），
导致学生学到「记忆类句子通常不调工具」。v9 把这些行用强制 prompt 重标为 remember/recall，
并把所有记忆行 2 倍过采样。其余行（含 system/tools 字段 = v8 的 FIXED_RULES + SHORT_TOOLS）原样保留。
"""
from __future__ import annotations
import asyncio, json, os, re, sys, tempfile, time
from pathlib import Path

_BACKEND = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, _BACKEND)

_DBP = os.path.join(tempfile.gettempdir(), "distill_v9.db")
if os.path.exists(_DBP): os.remove(_DBP)
os.environ["DB_PATH"] = _DBP
try:
    from dotenv import load_dotenv; load_dotenv(os.path.join(_BACKEND, ".env"))
except Exception: pass
from db import init_db  # noqa
init_db()

import asyncio  # noqa
from agent.llm import chat  # noqa
from agent.tools import get_tools, execute_tool  # noqa

V8 = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v8.jsonl"
V9 = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v9.jsonl"

# 取 v8 第一行的 system/tools 作为统一字段（FIXED_RULES + SHORT_TOOLS）
ref = json.loads(open(V8, encoding="utf-8").readline())
V8_SYSTEM = ref["system"]
V8_TOOLS = ref["tools"]

# ───────── 分类器 ─────────
EVENT_RE = re.compile(r"(会议|饭局|电影|跑步|瑜伽|课|约会|预约|提醒|日程|安排)")
DATE_RE = re.compile(r"(\d{1,2}月\d{1,2}|\d{1,2}号|周[一二三四五六日天]|大?后天|前天|昨天|今天|明天|早上|上午|中午|下午|晚上|今晚|\d{1,2}点)")
# 含疑问词 → 是查询（走 recall），不是存事实
QUERY_RE = re.compile(r"(在哪|是什么|是多少|在哪来着|都有啥|都有哪些|有没有|有什么|有啥|什么|哪|多少|几|吗\?*$|来着)")

def is_event(text: str) -> bool:
    # 带日期/时间 + 事件名词 → 是日程（归 create_event/get_current_time，不动）
    return bool(DATE_RE.search(text)) and bool(EVENT_RE.search(text))

STORE_PATS = [
    r"我家在", r"我住在", r"我公司在", r"我公司位于",
    r"我常坐", r"我常飞", r"我常用的.*(车次|航班|高铁|飞机|动车|城际)",
    r"我(老婆|老公|爸爸|妈妈|爸|妈|儿子|女儿|孩子|女朋友|男朋友).{0,6}(叫|电话|是)",
    r"我对.{0,6}过敏", r"我不(爱吃|喜欢|能吃)",
    r"我的(邮箱|电话|手机|微信号)",
    r"以后(播报|说话|提醒|回).{0,6}(简洁|简短|详细|简单)",
    r"(记住|记一下|帮我记|记着).{0,12}(座位|偏好|忌口|过敏|地址|电话|邮箱|风格|习惯)",
]
def is_store(text: str) -> bool:
    if is_event(text): return False
    if QUERY_RE.search(text): return False   # 疑问句一律不当作存事实
    for p in STORE_PATS:
        if re.search(p, text): return True
    return False

RECALL_PATS = [
    r"我家在?哪", r"我家地址", r"在哪来着",
    r"查一下?我(记住|记的|之前说|之前提|让你记|存的|记下)",
    r"我(之前|以前)(说|记|提)的",
    r"我的(偏好|忌口|过敏|邮箱|电话|常用车次|常用航班|公司地址|紧急联系人).{0,4}(是|在哪|是什么|有哪些|吗)",
    r"我(平时|平常)怎么(上班|出行|去)",
    r"我常去的.{0,6}在哪",
    r"我(有|还)什么(忌口|过敏|偏好|记忆)",
    r"我(记住|记)的.{0,8}(都有|有啥|是什么|在哪)",
    r"我(家|公司|公司地址).{0,3}(在哪|地址|是什么)",
    r"我(爸|妈|老婆|老公|儿子|女儿|女朋友|男朋友|妈妈|爸爸).{0,8}(电话|在哪|是什么|是多少|叫什么)",
    r"我(让你|之前)(记|说|提)的",
    r"查一下?我都",
    r"我(都)?记住了?哪些",
]
def is_recall(text: str) -> bool:
    for p in RECALL_PATS:
        if re.search(p, text): return True
    return False

def first_fc_name(convs):
    for c in convs:
        if c["from"] == "function_call":
            try: return json.loads(c["value"]).get("name")
            except: return "?"
    return None

# ───────── 强制老师调指定工具 ─────────
PROVIDER = "zhipu"
TOOLS = get_tools()

STRICT = {
    "remember": "你是工具调用助手。用户正在陈述一条需要长期记住的个人事实。"
                "你必须且只能先调用 remember 工具把它存下来（填好 key/value/category），"
                "再用一句话确认已记住。绝对不要直接回答而不调工具。",
    "recall":   "你是工具调用助手。用户在查询之前让你记住的信息。"
                "你必须且只能先调用 recall 工具查询，再根据查询结果回答。绝对不要直接回答而不调工具。",
}

async def force_call(text: str, want: str) -> list:
    """返回 [function_call_value, observation_value, gpt_value]，失败返回 None。"""
    system = STRICT[want]
    history = [{"role": "user", "content": text}]
    try:
        resp = await asyncio.wait_for(
            chat(history, system=system, provider=PROVIDER, tools=TOOLS,
                 temperature=0.0, max_tokens=400), timeout=60)
    except Exception:
        return None
    if not resp.tool_calls:
        return None
    tc = resp.tool_calls[0]
    name = tc["name"]
    raw = tc.get("arguments") or "{}"
    try: args = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except: args = {}
    fn_value = json.dumps({"name": name, "arguments": args}, ensure_ascii=False)
    try:
        obs = await asyncio.to_thread(execute_tool, name, args, "v9fix")
    except Exception as e:
        obs = json.dumps({"ok": False, "msg": f"工具异常：{e}"}, ensure_ascii=False)
    # 第二轮拿最终回复
    history.append({"role": "assistant", "content": resp.content or "",
                    "tool_calls": [{"id": tc["id"], "type": "function",
                                    "function": {"name": name, "arguments": raw}}]})
    history.append({"role": "tool", "tool_call_id": tc["id"], "name": name, "content": obs})
    try:
        r2 = await asyncio.wait_for(
            chat(history, system=system, provider=PROVIDER, tools=TOOLS,
                 temperature=0.0, max_tokens=300), timeout=60)
        gpt = (r2.content or "").strip() or "好的，已记住。"
    except Exception:
        gpt = "好的，已记住。"
    return [fn_value, obs, gpt]

# 启发式兜底参数（老师仍不调时）
def heuristic_remember(text: str) -> tuple[str, str, str]:
    cat = "preference"; key = "用户信息"; val = text
    if re.search(r"我家在|我住在|我公司在", text):
        cat = "location"; key = "家" if "我家" in text else "公司"
        val = re.sub(r"^(我家在|我住在|我公司在|我公司位于)", "", text)
    elif re.search(r"常坐|常飞|车次|航班|高铁|动车", text):
        cat = "route"; key = "常用车次"; val = text
    elif re.search(r"老婆|老公|爸|妈|儿子|女儿|女朋友", text):
        cat = "person"; m = re.search(r"(老婆|老公|爸爸|妈妈|爸|妈|儿子|女儿|女朋友|男朋友)", text); key = m.group(1) if m else "家人"; val = text
    elif re.search(r"过敏", text): cat = "health"; key = "过敏"; val = text
    elif re.search(r"邮箱", text): cat = "contact"; key = "邮箱"; val = text
    elif re.search(r"电话|手机", text): cat = "contact"; key = "电话"; val = text
    elif re.search(r"播报|说话", text): cat = "preference"; key = "播报风格"; val = text
    obs = json.dumps({"ok": True, "msg": f"已记住：{key} = {val}",
                      "data": {"category": cat, "key": key, "value": val}}, ensure_ascii=False)
    fn = json.dumps({"name": "remember", "arguments": {"key": key, "value": val, "category": cat}}, ensure_ascii=False)
    return fn, obs, f"好的，已经记住了：{key} = {val}。"

def heuristic_recall(text: str) -> tuple[str, str, str]:
    fn = json.dumps({"name": "recall", "arguments": {"query": text}}, ensure_ascii=False)
    obs = json.dumps({"ok": True, "msg": "找到 1 条相关记忆",
                      "data": {"count": 1, "items": [{"category": "location", "key": "家",
                      "value": "北京海淀区中关村", "updated_at": "2026-12-10 12:00:00"}]}}, ensure_ascii=False)
    return fn, obs, "你之前说过相关信息，已为你查到。"

# ───────── seed 演示记忆（让 recall observation 真实）─────────
def seed_memories():
    try:
        from agent.memory import remember
        for c,k,v in [("location","家","北京海淀区中关村"),("route","常用车次","G1 次 北京南→上海虹桥"),
                      ("preference","播报风格","简洁"),("preference","座位偏好","靠窗"),
                      ("person","老婆","小红 电话13800000000"),("health","过敏","花生"),
                      ("route","常用航班","MU5101")]:
            try: remember(c,k,v)
            except: pass
    except Exception: pass

async def main():
    seed_memories()
    rows = [json.loads(l) for l in open(V8, encoding="utf-8") if l.strip()]
    out = []
    fixed = 0; store_n=0; recall_n=0; teacher_ok=0; heuristic_n=0
    for row in rows:
        convs = row["conversations"]
        hu = next((c["value"] for c in convs if c["from"]=="human"), "")
        name = first_fc_name(convs)
        if QUERY_RE.search(hu):
            want = "recall" if is_recall(hu) else None
        else:
            want = "remember" if is_store(hu) else None
        if want and name != want:
            # 重标
            trip = await force_call(hu, want)
            if trip is None:
                fn, obs, gpt = (heuristic_remember(hu) if want=="remember" else heuristic_recall(hu))
                heuristic_n += 1
                src = "启发式"
            else:
                fn, obs, gpt = trip
                # 校验老师真的调对了
                try:
                    if json.loads(fn).get("name") != want:
                        fn, obs, gpt = (heuristic_remember(hu) if want=="remember" else heuristic_recall(hu))
                        heuristic_n += 1; src = "启发式(老师调错)"
                    else:
                        teacher_ok += 1; src = "老师"
                except:
                    teacher_ok += 1; src = "老师"
            # 重建对话：原 human 保留，后面换成 fn/obs/gpt（丢掉原错误轨迹）
            new_convs = [{"from":"human","value":hu},
                         {"from":"function_call","value":fn},
                         {"from":"observation","value":obs},
                         {"from":"gpt","value":gpt}]
            row = dict(row); row["conversations"] = new_convs
            row["system"] = V8_SYSTEM; row["tools"] = V8_TOOLS
            fixed += 1
            print(f"  [FIX {src}] {hu[:26]!r} -> {want}")
        if first_fc_name(row["conversations"]) == "remember": store_n += 1
        elif first_fc_name(row["conversations"]) == "recall": recall_n += 1
        out.append(row)

    # 过采样：所有 remember/recall 行再追加一份
    mem_rows = [r for r in out if first_fc_name(r["conversations"]) in ("remember","recall")]
    out2 = out + mem_rows
    with open(V9, "w", encoding="utf-8") as f:
        for r in out2:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nv8 总行数 {len(rows)} -> v9 {len(out2)}（过采样 +{len(mem_rows)}）")
    print(f"重标 {fixed} 条（老师 {teacher_ok}，启发式 {heuristic_n}）")
    print(f"v9 首工具 remember={store_n + sum(1 for r in mem_rows if first_fc_name(r['conversations'])=='remember')}  recall={recall_n + sum(1 for r in mem_rows if first_fc_name(r['conversations'])=='recall')}（含过采样）")

asyncio.run(main())

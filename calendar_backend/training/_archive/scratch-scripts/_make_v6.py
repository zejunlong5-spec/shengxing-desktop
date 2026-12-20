"""_make_v6.py —— 生成 v6 数据集。

相对 v5 的两个改动（都是为了解决 v5 退化到 36% 的根因）：
1. tools 极简化：每个工具只保留 name + 2~6 字描述，去掉 parameters，
   tools 从 ~491 token 降到 ~200，prefix 从 941 降到 ~650，
   让 system+5条路由规则在 cutoff=1024 下不再被截断（LF 截断砍掉的是前缀）。
2. 合并增量数据：读 shengxing_toolcall_v6_aug.jsonl（智谱老师补的
   set_location/remember/recall 样本），解决这三类训练集几乎空白的问题。

system 与 v5 完全一致（COMPACT_BASE + 5条路由规则 + 每条样本原有的记忆块），
conversations（老师黄金轨迹）原封不动。纯本地变换。
"""
import json
import statistics
from collections import Counter
from pathlib import Path

try:
    from transformers import AutoTokenizer
    HAS_TK = True
except Exception:
    HAS_TK = False

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SRC = DATA / "shengxing_toolcall.jsonl"
AUG = DATA / "shengxing_toolcall_v6_aug.jsonl"
DST = DATA / "shengxing_toolcall_v6.jsonl"

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)

ROUTING_RULES = (
    "\n\n【路由铁律】\n"
    "1. 说相对时间（明天/下周/几点/X月X号）要推算日程或查票时，先调 get_current_time 再算；"
    "问「今天/现在」的天气或航班动态直接调对应工具。\n"
    "2. 改或删日程前，先 query_events 拿 event_id 并向用户确认，绝不猜 event_id。\n"
    "3. search_poi、navigate_to 自动用定位：说附近/周边/导航/怎么去直接调，别先 get_location；"
    "只有问「我在哪/我的位置」才调 get_location。\n"
    "4. 说「我在XX/我的位置是XX/定位不准其实我在XX」时，立刻调 set_location 锚定到 XX。\n"
    "5. 说应长期记的信息（家/常坐车/偏好/联系人/播报风格）调 remember 存；问记住的内容调 recall 查。"
)

# 极简 tools：name + 2~6 字描述，无 parameters（与 v4 一致；评测时 eval 注入空 parameters）
V6_TOOLS = [
    {"type": "function", "function": {"name": "get_current_time", "description": "当前时间"}},
    {"type": "function", "function": {"name": "create_event", "description": "创建日程"}},
    {"type": "function", "function": {"name": "query_events", "description": "查询日程"}},
    {"type": "function", "function": {"name": "update_event", "description": "修改日程"}},
    {"type": "function", "function": {"name": "delete_event", "description": "删除日程"}},
    {"type": "function", "function": {"name": "query_trains", "description": "查火车票"}},
    {"type": "function", "function": {"name": "query_flights", "description": "查机票"}},
    {"type": "function", "function": {"name": "query_flight_status", "description": "航班动态"}},
    {"type": "function", "function": {"name": "query_weather", "description": "查天气"}},
    {"type": "function", "function": {"name": "get_location", "description": "我的定位"}},
    {"type": "function", "function": {"name": "search_poi", "description": "搜周边"}},
    {"type": "function", "function": {"name": "navigate_to", "description": "导航"}},
    {"type": "function", "function": {"name": "set_location", "description": "校正位置"}},
    {"type": "function", "function": {"name": "remember", "description": "记信息"}},
    {"type": "function", "function": {"name": "recall", "description": "查记忆"}},
]
TOOLS_STR = json.dumps(V6_TOOLS, ensure_ascii=False)


def extract_memory(system_full: str) -> str:
    idx = system_full.find("【用户长期记忆")
    return system_full[idx:] if idx >= 0 else ""


def first_tool_name(rec: dict) -> str | None:
    for c in rec.get("conversations", []):
        if c.get("from") == "function_call":
            try:
                return json.loads(c["value"]).get("name")
            except Exception:
                return None
    return "(no_tool)"


def load_rows() -> list[dict]:
    rows = []
    for p in (SRC, AUG):
        if not p.exists():
            print(f"[v6] 跳过不存在的文件: {p}")
            continue
        n = 0
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
                n += 1
            except Exception:
                pass
        print(f"[v6] 读取 {p.name}: {n} 行")
    # 按 human 文本去重保序（增量可能与原始有少量重叠）
    seen = set()
    uniq = []
    for r in rows:
        h = next((c.get("value") for c in r.get("conversations", []) if c.get("from") == "human"), None)
        if h and h in seen:
            continue
        if h:
            seen.add(h)
        uniq.append(r)
    return uniq


def main() -> None:
    rows = load_rows()
    print(f"[v6] 合并去重后总行数: {len(rows)}")
    json.loads(TOOLS_STR)  # 校验 tools JSON 合法

    tk = None
    if HAS_TK:
        try:
            tk = AutoTokenizer.from_pretrained(
                "D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
        except Exception as e:
            print(f"[v6] tokenizer 加载失败: {e}；跳过长度统计")

    def toks(x):
        return len(tk.encode(str(x))) if tk else 0

    new_rows, sysl, tooll, totals = [], [], [], []
    tool_counter: Counter = Counter()
    for d in rows:
        mem = extract_memory(d.get("system", ""))
        ns = COMPACT_BASE + ROUTING_RULES + ("\n\n" + mem if mem else "")
        nd = dict(d)
        nd["system"] = ns
        nd["tools"] = TOOLS_STR
        conv = "\n".join(str(c.get("value", "")) for c in d.get("conversations", []))
        sysl.append(toks(ns))
        tooll.append(toks(TOOLS_STR))
        totals.append(toks(ns) + toks(TOOLS_STR) + toks(conv))
        new_rows.append(nd)
        tool_counter[first_tool_name(d)] += 1

    with open(DST, "w", encoding="utf-8") as f:
        for r in new_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[v6] wrote {len(new_rows)} rows -> {DST}")

    if tk:
        a = sorted(totals)
        def pct(p):
            return a[min(len(a) - 1, int(len(a) * p / 100))]
        prefix_med = statistics.median([s + t for s, t in zip(sysl, tooll)])
        print(f"[v6] system median {statistics.median(sysl):.0f}  "
              f"tools median {statistics.median(tooll):.0f}  "
              f"prefix median {prefix_med:.0f}")
        print(f"[v6] total: p50 {pct(50)} p90 {pct(90)} p95 {pct(95)} max {max(totals)}")
        for cut in (1024, 1280):
            print(f"[v6] >{cut}: {sum(x > cut for x in totals)} / {len(totals)} "
                  f"({sum(x > cut for x in totals)/len(totals)*100:.0f}%)")

    print("[v6] 首工具分布:")
    for name, cnt in tool_counter.most_common():
        print(f"   {name:24s} {cnt}")


if __name__ == "__main__":
    main()

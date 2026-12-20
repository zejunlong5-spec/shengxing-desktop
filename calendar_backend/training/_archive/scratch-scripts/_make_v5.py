"""生成 v5 数据集：在 v4 极简 tools 基础上，把 system 里被删掉的 5 条路由规则加回来。

背景：v4 精简把 system 压成 3 句话基座 + 记忆块，丢掉了 5 条关键路由规则
（相对时间→get_current_time / 改删日程先 query_events / search_poi·navigate_to
自动定位 / 我在XX→set_location / 记事实 remember·查记忆 recall），导致老师
同前缀命中率从 92% 掉到 75%，学生只学到 44%。v5 把这 5 条规则用极简措辞塞回
system，tools 完全复用 v4 的最精简版（保证训练/评测前缀一致），conversations
（老师黄金轨迹）原封不动。纯本地变换，不重跑老师、不烧 API。"""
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
SRC = DATA / "shengxing_toolcall.jsonl"       # 原始：完整老师轨迹 + 完整 system/tools
V4_TOOLS_SRC = DATA / "shengxing_toolcall_v4.jsonl"  # 复用 v4 的极简 tools
DST = DATA / "shengxing_toolcall_v5.jsonl"

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)

# v4 精简时被删掉、导致老师命中率从 92% 掉到 75% 的 5 条路由规则（极精简措辞，压 token）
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


def extract_memory(system_full: str) -> str:
    idx = system_full.find("【用户长期记忆")
    return system_full[idx:] if idx >= 0 else ""


def load_v4_tools_str() -> str:
    """复用 v4 第一行的极简 tools 字符串，保证训练/评测前缀完全一致。"""
    with open(V4_TOOLS_SRC, encoding="utf-8") as f:
        row = json.loads(f.readline())
    return row["tools"]


def first_tool_name(rec: dict) -> str | None:
    for c in rec.get("conversations", []):
        if c.get("from") == "function_call":
            try:
                return json.loads(c["value"]).get("name")
            except Exception:
                return None
    return "(no_tool)"


def main() -> None:
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8") if l.strip()]
    print(f"[v5] src rows: {len(rows)}")

    tools_str = load_v4_tools_str()
    # 校验 tools 是合法 JSON
    json.loads(tools_str)

    tk = None
    if HAS_TK:
        try:
            tk = AutoTokenizer.from_pretrained(
                "D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
        except Exception as e:
            print(f"[v5] tokenizer load failed: {e}; skip length stats")

    def toks(x):
        return len(tk.encode(str(x))) if tk else 0

    new_rows = []
    sysl, tooll, totals = [], [], []
    tool_counter: Counter = Counter()
    for d in rows:
        mem = extract_memory(d.get("system", ""))
        ns = COMPACT_BASE + ROUTING_RULES + ("\n\n" + mem if mem else "")
        nd = dict(d)
        nd["system"] = ns
        nd["tools"] = tools_str
        conv = "\n".join(str(c.get("value", "")) for c in d.get("conversations", []))
        sysl.append(toks(ns))
        tooll.append(toks(tools_str))
        totals.append(toks(ns) + toks(tools_str) + toks(conv))
        new_rows.append(nd)
        tool_counter[first_tool_name(d)] += 1

    with open(DST, "w", encoding="utf-8") as f:
        for r in new_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[v5] wrote {len(new_rows)} rows -> {DST}")

    if tk:
        a = sorted(totals)
        def pct(p):
            return a[min(len(a) - 1, int(len(a) * p / 100))]
        print(f"[v5] system median {statistics.median(sysl):.0f}  "
              f"tools median {statistics.median(tooll):.0f}  "
              f"prefix median {statistics.median([s+t for s,t in zip(sysl,tooll)]):.0f}")
        print(f"[v5] total: p50 {pct(50)} p90 {pct(90)} p95 {pct(95)} p99 {pct(99)} max {max(totals)}")
        for cut in (1024, 1280, 1536):
            print(f"[v5] >{cut}: {sum(x > cut for x in totals)} / {len(totals)} "
                  f"({sum(x > cut for x in totals)/len(totals)*100:.0f}%)")

    print("[v5] 首工具分布（看欠采样）:")
    for name, cnt in tool_counter.most_common():
        print(f"   {name:24s} {cnt}")

    # 展示一条 system 前缀，人工核对规则已写入
    print("--- v5 system 前 600 字 ---")
    print(new_rows[0]["system"][:600])


if __name__ == "__main__":
    main()

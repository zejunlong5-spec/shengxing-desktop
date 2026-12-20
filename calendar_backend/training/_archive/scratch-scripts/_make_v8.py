"""_make_v8.py —— 在 v7 基础上微调：恢复规则1的天气/航班明确语义。

v7 结果 41.0% 的两个遗留问题：
1. query_weather 从 v6 的 3/4 退到 1/4——v7 把规则1压太狠，丢了
   「问今天/现在的天气→直接调 query_weather，不先 get_current_time」的明确语义，
   导致「北京今天天气」误调 get_current_time。
2. remember/recall/flight_status 仍 0 命中——诊断确认这些样本在 v7 里 0% 截断
   （remember p50=676、recall p50=691、flight_status p50=823），数据干净但模型
   欠拟合（step100 loss 1.12 > v6 的 0.82，且出现退化重复输出）。v8 训满 185 步。

v8 数据 = v7 的对话（observation 已截断）+ v7 的短 tools + 恢复语义的规则1。
"""
import json
import statistics
from collections import Counter
from pathlib import Path
from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent
_V7 = HERE / "data" / "shengxing_toolcall_v7.jsonl"
_V8 = HERE / "data" / "shengxing_toolcall_v8.jsonl"
_tok = AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)

# 规则1恢复「今天/现在天气或航班→直接调对应工具，不先 get_current_time」的明确语义
FIXED_RULES = (
    "\n\n【路由铁律】\n"
    "1.含相对时间要建日程/查票→先get_current_time；但问「今天/现在」的天气或航班动态→"
    "直接调query_weather或query_flight_status，不要先get_current_time。\n"
    "2.改/删日程→先query_events拿event_id再确认，别猜id。\n"
    "3.附近/周边/导航/怎么去→直接search_poi或navigate_to；问我在哪→get_location。\n"
    "4.说我在XX/定位不准其实在XX→set_location锚定XX。\n"
    "5.应长期记的信息→remember存；问记住的内容→recall查。"
)

# 与 v7 相同的短 tools
SHORT_TOOLS = [
    {"type": "function", "function": {"name": "get_current_time", "description": "时间"}},
    {"type": "function", "function": {"name": "create_event", "description": "建日程"}},
    {"type": "function", "function": {"name": "query_events", "description": "查日程"}},
    {"type": "function", "function": {"name": "update_event", "description": "改日程"}},
    {"type": "function", "function": {"name": "delete_event", "description": "删日程"}},
    {"type": "function", "function": {"name": "query_trains", "description": "查火车"}},
    {"type": "function", "function": {"name": "query_flights", "description": "查机票"}},
    {"type": "function", "function": {"name": "query_flight_status", "description": "航班动态"}},
    {"type": "function", "function": {"name": "query_weather", "description": "查天气"}},
    {"type": "function", "function": {"name": "get_location", "description": "定位"}},
    {"type": "function", "function": {"name": "search_poi", "description": "搜周边"}},
    {"type": "function", "function": {"name": "navigate_to", "description": "导航"}},
    {"type": "function", "function": {"name": "set_location", "description": "校正位置"}},
    {"type": "function", "function": {"name": "remember", "description": "记忆"}},
    {"type": "function", "function": {"name": "recall", "description": "查记忆"}},
]
TOOLS_STR = json.dumps(SHORT_TOOLS, ensure_ascii=False)
SYSTEM_STR = COMPACT_BASE + FIXED_RULES


def first_tool(row):
    for c in row["conversations"]:
        if c.get("from") == "function_call":
            try:
                return json.loads(c["value"])["name"]
            except Exception:
                return "(parse_err)"
    return "(no_tool)"


def n_tokens(*parts):
    return len(_tok.encode("\n".join(str(p) for p in parts)))


def main():
    rows = [json.loads(l) for l in open(_V7, encoding="utf-8")]
    sysl, tooll, totals, ft = [], [], [], Counter()
    with open(_V8, "w", encoding="utf-8") as f:
        for r in rows:
            # 复用 v7 的 conversations（observation 已截断），只换 system/tools
            r2 = {"system": SYSTEM_STR, "tools": TOOLS_STR, "conversations": r["conversations"]}
            f.write(json.dumps(r2, ensure_ascii=False) + "\n")
            conv_text = "\n".join(c.get("value", "") for c in r2["conversations"])
            sysl.append(n_tokens(SYSTEM_STR))
            tooll.append(n_tokens(TOOLS_STR))
            totals.append(n_tokens(SYSTEM_STR, TOOLS_STR, conv_text))
            ft[first_tool(r2)] += 1
    totals.sort()
    n = len(totals)
    p = lambda q: totals[min(n - 1, int(n * q))]
    print(f"[v8] wrote {n} rows -> {_V8}")
    print(f"[v8] system median {statistics.median(sysl):.0f}  "
          f"tools median {statistics.median(tooll):.0f}  "
          f"prefix median {statistics.median([s+t for s,t in zip(sysl,tooll)]):.0f}")
    print(f"[v8] total p50={p(0.5)} p90={p(0.9)} p95={p(0.95)} max={totals[-1]}")
    for cut in (1024, 1280):
        over = sum(1 for x in totals if x > cut)
        print(f"[v8] >{cut}: {over}/{n} ({over/n*100:.0f}%)")
    print("[v8] 首工具分布:", dict(ft))


if __name__ == "__main__":
    main()

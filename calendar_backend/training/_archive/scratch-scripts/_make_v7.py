"""_make_v7.py —— 在 v6 基础上解决「训练 target 被 cutoff 切碎」。

两步压缩，让几乎所有样本完整落入 cutoff=1024（VRAM 安全档）：
1. 每条 observation 截到 OBS_CAP 字（首工具路由不依赖完整 POI/车次 JSON）—— 杀长尾。
2. prefix 再砍短：system 去掉【用户长期记忆】块、5 条规则压到 ~130 token、
   tools 描述缩到 2~3 字 —— prefix 从 819 降到 ~520，给对话留足空间。

v6 诊断证据：各类别 %>1024 截断率与评测失分一一对应（navigate_to 100%→0/3，
recall 93%→0/3，get_location 0%→2/3）。cutoff 从右侧切，切碎 function_call/gpt
target → 模型回退成纯文本回复。v7 让 target 完整保留。
"""
import json
import statistics
from collections import Counter
from pathlib import Path
from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent
_V6 = HERE / "data" / "shengxing_toolcall_v6.jsonl"
_V7 = HERE / "data" / "shengxing_toolcall_v7.jsonl"
_OBS_CAP = 250

_tok = AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)

# 5 条规则压到 ~130 token（v6 版 ~260），语义不变
TERSE_RULES = (
    "\n\n【路由铁律】\n"
    "1.含相对时间建日程/查票→先get_current_time；问今/现在天气或航班→直接调。\n"
    "2.改/删日程→先query_events拿event_id再确认，别猜id。\n"
    "3.附近/周边/导航/怎么去→直接search_poi或navigate_to；问我在哪→get_location。\n"
    "4.我在XX/定位不准其实在XX→set_location。\n"
    "5.记长期信息→remember；问记住的内容→recall。"
)

# tools 描述缩到 2~3 字（v6 是 2~6 字）；仍无 parameters（eval 注入空 schema）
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
SYSTEM_STR = COMPACT_BASE + TERSE_RULES


def trim_conv(conv):
    out = []
    for c in conv:
        role = c.get("from")
        val = c.get("value", "")
        if role == "observation" and len(val) > _OBS_CAP:
            val = val[:_OBS_CAP] + "…[truncated]"
        out.append({"from": role, "value": val})
        if role == "gpt":
            break
    return out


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
    rows = [json.loads(l) for l in open(_V6, encoding="utf-8")]
    sysl, tooll, totals, ft = [], [], [], Counter()
    with open(_V7, "w", encoding="utf-8") as f:
        for r in rows:
            conv = trim_conv(r["conversations"])
            r2 = {"system": SYSTEM_STR, "tools": TOOLS_STR, "conversations": conv}
            f.write(json.dumps(r2, ensure_ascii=False) + "\n")
            conv_text = "\n".join(c.get("value", "") for c in conv)
            sysl.append(n_tokens(SYSTEM_STR))
            tooll.append(n_tokens(TOOLS_STR))
            totals.append(n_tokens(SYSTEM_STR, TOOLS_STR, conv_text))
            ft[first_tool(r2)] += 1
    totals.sort()
    n = len(totals)
    p = lambda q: totals[min(n - 1, int(n * q))]
    print(f"[v7] wrote {n} rows -> {_V7}")
    print(f"[v7] system median {statistics.median(sysl):.0f}  "
          f"tools median {statistics.median(tooll):.0f}  "
          f"prefix median {statistics.median([s+t for s,t in zip(sysl,tooll)]):.0f}")
    print(f"[v7] total p50={p(0.5)} p90={p(0.9)} p95={p(0.95)} p99={p(0.99)} max={totals[-1]}")
    for cut in (1024, 1280):
        over = sum(1 for x in totals if x > cut)
        print(f"[v7] >{cut}: {over}/{n} ({over/n*100:.0f}%)")
    print("[v7] 首工具分布:", dict(ft))


if __name__ == "__main__":
    main()

"""压缩训练数据的 system/tools 前缀，保留 conversations（老师黄金轨迹）不变。

原因：原数据每条重复 ~5700 token 的固定前缀（system~3045 + tools~2663），
导致 cutoff_len=2048 时对话被截断，模型学不到函数调用模式；且序列过长引发
显存/TDR 崩溃。压缩后前缀 ~1000 token，绝大多数样本能完整放进 cutoff_len。

不重跑老师（28 分钟），纯本地变换：
  - tools：保留 name + 一句话描述 + 参数名/类型/enum，剥掉参数的冗长 description
  - system：精简人设基座 + 保留每条样本的【用户长期记忆】块
  - conversations：原封不动
输出：training/data/shengxing_toolcall_v2.jsonl（原文件保留不动）。
"""
import json, statistics, sys
from pathlib import Path

try:
    from transformers import AutoTokenizer
    HAS_TK = True
except Exception:
    HAS_TK = False

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SRC = DATA / "shengxing_toolcall.jsonl"
DST = DATA / "shengxing_toolcall_v2.jsonl"

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)


def compact_tools(tools_json_str: str) -> str:
    tools = json.loads(tools_json_str)
    out = []
    for t in tools:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        name = fn.get("name", "")
        desc = fn.get("description", "") or ""
        terse = desc.split("。")[0].split("\n")[0].strip()[:48]
        params = fn.get("parameters", {}) or {}
        props = params.get("properties", {}) or {}
        compact_props = {}
        for k, v in props.items():
            if isinstance(v, dict):
                item: dict = {"type": v.get("type", "string")}
                if "enum" in v:
                    item["enum"] = v["enum"]
                compact_props[k] = item
            else:
                compact_props[k] = v
        new_params = {"type": "object", "properties": compact_props}
        if params.get("required"):
            new_params["required"] = params["required"]
        out.append({"type": "function",
                    "function": {"name": name, "description": terse,
                                 "parameters": new_params}})
    return json.dumps(out, ensure_ascii=False)


def compact_system(s: str) -> str:
    idx = s.find("【用户长期记忆")
    mem = s[idx:] if idx >= 0 else ""
    return COMPACT_BASE + ("\n\n" + mem if mem else "")


def main() -> None:
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8") if l.strip()]
    print(f"[compact] src rows: {len(rows)}")

    tk = None
    if HAS_TK:
        try:
            tk = AutoTokenizer.from_pretrained(
                "D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
        except Exception as e:
            print(f"[compact] tokenizer load failed: {e}; skip length stats")

    def toks(x):
        return len(tk.encode(str(x))) if tk else 0

    new_rows = []
    old_sys, old_tool, old_total = [], [], []
    new_sys, new_tool, new_total = [], [], []
    for d in rows:
        s0, t0 = d.get("system", ""), d.get("tools", "")
        old_sys.append(toks(s0)); old_tool.append(toks(t0))
        old_total.append(toks(s0) + toks(t0) + toks(
            "\n".join(str(c.get("value", "")) for c in d.get("conversations", []))))
        nd = dict(d)
        nd["system"] = compact_system(d.get("system", ""))
        nd["tools"] = compact_tools(d.get("tools", ""))
        new_sys.append(toks(nd["system"])); new_tool.append(toks(nd["tools"]))
        new_total.append(toks(nd["system"]) + toks(nd["tools"]) + toks(
            "\n".join(str(c.get("value", "")) for c in d.get("conversations", []))))
        new_rows.append(nd)

    with open(DST, "w", encoding="utf-8") as f:
        for r in new_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[compact] wrote {len(new_rows)} rows -> {DST}")

    if tk:
        def pct(arr, p):
            a = sorted(arr); return a[min(len(a)-1, int(len(a)*p/100))]
        print(f"[compact] system  tokens: old median {statistics.median(old_sys):.0f} -> new {statistics.median(new_sys):.0f}")
        print(f"[compact] tools   tokens: old median {statistics.median(old_tool):.0f} -> new {statistics.median(new_tool):.0f}")
        for label, arr in [("old total", old_total), ("new total", new_total)]:
            print(f"[compact] {label}: p50 {pct(arr,50)} p90 {pct(arr,90)} p95 {pct(arr,95)} p99 {pct(arr,99)} max {max(arr)}")
        print(f"[compact] new >1024: {sum(1 for x in new_total if x>1024)}  >1536: {sum(1 for x in new_total if x>1536)}  >2048: {sum(1 for x in new_total if x>2048)}")


if __name__ == "__main__":
    main()

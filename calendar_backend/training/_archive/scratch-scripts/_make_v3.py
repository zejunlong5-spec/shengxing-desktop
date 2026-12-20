"""生成 v3 数据集：在 v2 基础上进一步极简 tools（只留名称+短描述+参数名占位），
让前缀降到 ~600 token，配合 cutoff_len=1024 覆盖大部分样本完整长度。
conversations 不动；system 复用 v2 精简基座 + 保留记忆块。"""
import json, statistics
from pathlib import Path

try:
    from transformers import AutoTokenizer
    HAS_TK = True
except Exception:
    HAS_TK = False

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SRC = DATA / "shengxing_toolcall.jsonl"
DST = DATA / "shengxing_toolcall_v3.jsonl"

COMPACT_BASE = (
    "你是「声行」的智能助手小伴，服务盲人及明眼人用户，全程用语音能听懂的简洁中文交流。"
    "能力：日程管理（创建/查询/修改/删除）、查火车票与机票、航班动态、天气、定位、周边搜索、导航、记忆。"
    "需要真实信息或执行操作时调用对应工具；参数不全时先向用户追问；纯聊天或无需工具时直接回答，不要硬调工具。"
)


def minimal_tools(s: str) -> str:
    tools = json.loads(s)
    out = []
    for t in tools:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        name = fn.get("name", "")
        desc = (fn.get("description", "") or "").split("。")[0].split("\n")[0].strip()[:30]
        params = fn.get("parameters", {}) or {}
        props = params.get("properties", {}) or {}
        compact_props = {k: {} for k in props}   # 只保留参数名占位，去掉 type/描述/enum
        new_params = {"type": "object", "properties": compact_props}
        if params.get("required"):
            new_params["required"] = params["required"]
        out.append({"type": "function",
                    "function": {"name": name, "description": desc,
                                 "parameters": new_params}})
    return json.dumps(out, ensure_ascii=False)


def compact_system(s: str) -> str:
    idx = s.find("【用户长期记忆")
    mem = s[idx:] if idx >= 0 else ""
    return COMPACT_BASE + ("\n\n" + mem if mem else "")


def main() -> None:
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8") if l.strip()]
    tk = None
    if HAS_TK:
        try:
            tk = AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
        except Exception:
            pass
    def toks(x): return len(tk.encode(str(x))) if tk else 0

    new_rows, totals, sysl, tooll = [], [], [], []
    for d in rows:
        ns = compact_system(d.get("system", ""))
        nt = minimal_tools(d.get("tools", ""))
        conv = "\n".join(str(c.get("value", "")) for c in d.get("conversations", []))
        sysl.append(toks(ns)); tooll.append(toks(nt)); totals.append(toks(ns)+toks(nt)+toks(conv))
        nd = dict(d); nd["system"] = ns; nd["tools"] = nt
        new_rows.append(nd)
    with open(DST, "w", encoding="utf-8") as f:
        for r in new_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[v3] wrote {len(new_rows)} -> {DST}")
    if tk:
        a = sorted(totals)
        def pct(p): return a[min(len(a)-1, int(len(a)*p/100))]
        print(f"[v3] system median {statistics.median(sysl):.0f}  tools median {statistics.median(tooll):.0f}")
        print(f"[v3] total: p50 {pct(50)} p90 {pct(90)} p95 {pct(95)} p99 {pct(99)} max {max(totals)}")
        print(f"[v3] >768:{sum(x>768 for x in totals)} >1024:{sum(x>1024 for x in totals)} >1536:{sum(x>1536 for x in totals)}")
    # 展示一条 tools
    print("--- v3 tools sample ---")
    print(new_rows[0]["tools"][:500])


if __name__ == "__main__":
    main()

"""审计首轮路由 SFT 数据与评测用例。

用法（后端 venv 即可，无需 torch）：
  python audit_labels.py --dataset <vN.jsonl> [--cases <heldout.json>]
  python audit_labels.py --dataset <vN.jsonl> --run-eval <BACKEND/run_eval.py>

检查：
  1) 每条是否为 human -> function_call/gpt 两轮；
  2) 同一 human 是否存在互相冲突的首工具标签；
  3) 用例话术在训练中的精确覆盖、是否至少有一条标签等于 expected；
  4) 各首工具样本数。
退出码：文件格式错误为 2，否则 0（发现冲突只告警，便于继续查看完整报告）。
"""
from __future__ import annotations

import argparse
import ast
import json
from collections import Counter, defaultdict
from pathlib import Path


def first_human(row):
    convs = row.get("conversations") or []
    for c in convs:
        if c.get("from") == "human":
            return c.get("value", "")
    return ""


def first_tool(row):
    convs = row.get("conversations") or []
    for c in convs:
        if c.get("from") == "function_call":
            try:
                return json.loads(c.get("value", "{}")).get("name")
            except Exception:
                return "?parse"
        if c.get("from") == "gpt":
            return None
    return "?no_target"


def load_cases(path: Path | None, run_eval: Path | None):
    if path:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [tuple(x) for x in data], path.name
    assert run_eval and run_eval.exists(), "需要 --cases 或有效的 --run-eval"
    tree = ast.parse(run_eval.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "CASES":
                    return ast.literal_eval(node.value), run_eval.name
    raise SystemExit("run_eval.py 中未找到 CASES")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--cases")
    ap.add_argument("--run-eval")
    args = ap.parse_args()

    ds_path = Path(args.dataset)
    rows = [json.loads(line) for line in ds_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    bad_shape = 0
    by_human = defaultdict(list)
    counts = Counter()
    for i, row in enumerate(rows, 1):
        convs = row.get("conversations") or []
        if len(convs) != 2 or convs[0].get("from") != "human" or \
                convs[1].get("from") not in ("function_call", "gpt"):
            bad_shape += 1
        tool = first_tool(row)
        counts[tool or "(none)"] += 1
        by_human[first_human(row)].append(tool)

    print(f"dataset={ds_path}  rows={len(rows)}  bad_shape={bad_shape}")
    print("首工具分布:", dict(counts.most_common()))

    conflicts = {h: ts for h, ts in by_human.items() if len(set(ts)) > 1}
    print(f"同句标签冲突: {len(conflicts)} 组")
    for h, ts in list(conflicts.items())[:20]:
        print(f"  {h[:40]!r}: {dict(Counter(ts))}")

    cases_name = None
    if args.cases or args.run_eval:
        cases, cases_name = load_cases(
            Path(args.cases) if args.cases else None,
            Path(args.run_eval) if args.run_eval else None,
        )
        exact = 0
        consistent = 0
        all_wrong = []
        missing = []
        for label, text, expected in cases:
            if text not in by_human:
                missing.append((label, text, expected))
                continue
            exact += 1
            tools = by_human[text]
            if any(t == expected for t in tools):
                consistent += 1
            else:
                all_wrong.append((label, text, expected, dict(Counter(tools))))
        total = len(cases)
        print(f"\ncases={cases_name} total={total}")
        print(f"精确覆盖={exact}/{total} ({exact/total*100:.1f}%)")
        print(f"覆盖且至少一条标签==expected={consistent}/{exact}")
        print(f"未覆盖={len(missing)}；覆盖但标签全不符={len(all_wrong)}")
        for label, text, expected, tools in all_wrong[:30]:
            print(f"  WRONG [{label}] {text[:34]!r} expected={expected} train={tools}")
        for label, text, expected in missing[:15]:
            print(f"  MISS  [{label}] {text[:34]!r} expected={expected}")

    if bad_shape:
        raise SystemExit(2)


if __name__ == "__main__":
    main()

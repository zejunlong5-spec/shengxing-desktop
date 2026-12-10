"""eval_student.py —— 评测微调后的学生模型。

把训练好的 LoRA 用 LLaMA-Factory 起一个 OpenAI 兼容服务：
    llamafactory-cli api \
        --model_name_or_path <base_model> \
        --adapter_name_or_path training/saves/qwen3b-toolcall \
        --template qwen --finetuning_type lora \
        --quantization_bit 4 \
        --port 8001
然后跑本脚本，用和 run_eval.py 完全相同的 61 条金标话术 + 相同的
「首工具路由」判定，对比学生模型 vs 老师(qwen4-max) 的命中率。

用法（项目 venv，不需要 torch）：
    set STUDENT_BASE_URL=http://127.0.0.1:8001/v1
    set STUDENT_MODEL=qwen3b-toolcall
    .venv\\Scripts\\python.exe training\\eval_student.py
报告写入 %TEMP%\\student_eval_report.txt，并在控制台打印命中/未命中明细。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

_BACKEND = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, _BACKEND)

# 复用 run_eval 的 61 条金标 + 它搭好的临时库/日志静默
import run_eval  # noqa: E402  —— 会设置 DB_PATH 到临时库并 init_db
from run_eval import CASES, SYSTEM_PROMPT  # noqa: E402
from agent.tools import get_tools, get_tool_names  # noqa: E402

_BASE = os.getenv("STUDENT_BASE_URL", "http://127.0.0.1:8001/v1")
_MODEL = os.getenv("STUDENT_MODEL", "qwen3b-toolcall")
_API_KEY = os.getenv("STUDENT_API_KEY", "local")
_REPORT = os.getenv("EVAL_REPORT_PATH") or os.path.join(tempfile.gettempdir(), "student_eval_report.txt")

# 可选：自定义用例集 JSON，格式 [[label, text, expected], ...]，expected 可为 null。
# 未设置时沿用 run_eval.CASES（61 条原始金标）。
_CASES_FILE = os.getenv("EVAL_CASES_FILE", "").strip()
if _CASES_FILE:
    with open(_CASES_FILE, encoding="utf-8") as _f:
        CASES = [tuple(x) for x in json.load(_f)]
_CASES_NAME = Path(_CASES_FILE).name if _CASES_FILE else "run_eval.CASES(原始61条)"


def _compact_prefix():
    """加载训练时用的精简 system + tools（与训练前缀完全一致）。
    用环境变量 EVAL_DATASET_VER 切换 v4/v5，默认 v5（含路由规则）。"""
    ver = os.getenv("EVAL_DATASET_VER", "v5")
    p = Path(__file__).resolve().parent / "data" / f"shengxing_toolcall_{ver}.jsonl"
    with open(p, encoding="utf-8") as f:
        row = json.loads(f.readline())
    tools = json.loads(row["tools"])
    # 推理接口要求每个 tool 带 parameters 字段（v4 精简时去掉了），补空 schema
    for t in tools:
        fn = t.setdefault("function", {})
        fn.setdefault("parameters", {"type": "object", "properties": {}})
    return row["system"], tools


_COMPACT_SYSTEM, _COMPACT_TOOLS = _compact_prefix()


def first_tool_of(step_tool: str, step_args: dict) -> str | None:
    """与 run_eval 完全一致的首工具归一化逻辑。"""
    if step_tool == "create_event":
        action = (step_args or {}).get("action", "create")
        return {"create": "create", "update": "update", "delete": "delete",
                "query": "query"}.get(action)
    return step_tool


async def one(u: str) -> tuple[str | None, str | None]:
    from openai import AsyncOpenAI
    cli = AsyncOpenAI(base_url=_BASE, api_key=_API_KEY, timeout=60.0)
    try:
        resp = await cli.chat.completions.create(
            model=_MODEL,
            messages=[{"role": "system", "content": _COMPACT_SYSTEM},
                      {"role": "user", "content": u}],
            tools=_COMPACT_TOOLS,
            temperature=0.0,
            max_tokens=512,
        )
    except Exception as e:
        return None, f"ERR:{e}"
    msg = resp.choices[0].message
    if not msg.tool_calls:
        return None, "(no tool)"
    tc = msg.tool_calls[0].function
    try:
        args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else (tc.arguments or {})
    except Exception:
        args = {}
    return first_tool_of(tc.name, args), f"{tc.name}({json.dumps(args, ensure_ascii=False)[:40]})"


async def main() -> None:
    # 模拟前端注入定位（search_poi / navigate_to 依赖 session_store）
    try:
        from agent.session_store import set_session_location
        set_session_location("eval_student", 39.9042, 116.4074, "北京市")
    except Exception:
        pass

    t0 = time.time()
    hit, miss = 0, 0
    header = [f"学生模型评测  base={_BASE}  model={_MODEL}",
              f"用例集={_CASES_NAME}",
              f"话术数={len(CASES)}  时间={time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    lines = list(header)
    # 增量写报告：即使中途崩溃也保留已完成的结果
    with open(_REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(header) + "\n")
        f.flush()
        for label, u, expected in CASES:
            try:
                got, detail = await asyncio.wait_for(one(u), timeout=90)
            except asyncio.TimeoutError:
                got, detail = None, "TIMEOUT"
            ok = (got == expected)
            if ok:
                hit += 1
            else:
                miss += 1
            tag = "OK " if ok else "MISS"
            line = f"[{tag}] exp={str(expected):14s} got={str(got):14s} | {u[:30]!r}  {detail}"
            lines.append(line)
            f.write(line + "\n")
            f.flush()
        total = len(CASES)
        rate = hit / total * 100 if total else 0
        summary = f"命中 {hit}/{total} = {rate:.1f}%   未命中 {miss}   耗时 {time.time()-t0:.0f}s"
        lines += ["", summary]
        f.write("\n" + summary + "\n")
    print("\n".join(lines))
    print(f"\n报告已写入: {_REPORT}")


if __name__ == "__main__":
    asyncio.run(main())

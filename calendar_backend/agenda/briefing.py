"""
每日简报（Day4）。

LLM 主路径复用 nlp_parser 的千问范式（DashScope OpenAI 兼容、qwen-plus、去 fence 解析），
但做两点稳健化：
  1. 客户端【惰性构造】：os.environ.get（而非 nlp_parser 的硬取），没配 key 不崩，直接走模板；
  2. 任何异常（无 openai 包 / 超时 / JSON 解析失败）都降级为规则模板（method="fallback"）。
"""

import json
import os
from datetime import datetime
from typing import List, Dict, Any, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("briefing")

_SYS = """你是日程简报助手。基于给定的按天分组事件，为每一天写一段 2-4 句的中文简报：
概述当天安排、点出时间紧凑或冲突、给一句可执行的小建议。语气简洁友好，不要编造不存在的事件。
严格输出 JSON 数组（不要 markdown、不要注释）：
[{"date":"YYYY-MM-DD","summary":"...","tips":["..."]}]"""


def _client() -> Optional[Any]:
    key = os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=key,
                      base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
    except Exception as e:
        logger.warning(f"简报 LLM 客户端不可用，改用模板: {e}")
        return None


def _has_tight(items: List[Dict[str, Any]], minutes: int = 30) -> bool:
    s = sorted(items, key=lambda x: x["time"])
    for a, b in zip(s, s[1:]):
        try:
            ga = datetime.strptime(a["time"], "%H:%M")
            gb = datetime.strptime(b["time"], "%H:%M")
        except ValueError:
            continue
        if 0 <= (gb - ga).total_seconds() / 60 < minutes:
            return True
    return False


def _fallback(by_day: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for d in by_day:
        items = d.get("items", [])
        if not items:
            out.append({"date": d["date"], "weekday": d.get("weekday", ""),
                        "summary": "今天没有安排，可以好好休息或处理积压事项。", "tips": []})
            continue
        head = "、".join(f'{i["time"]}{i["title"]}' for i in items[:3])
        more = f" 等 {len(items)} 项" if len(items) > 3 else ""
        out.append({
            "date": d["date"], "weekday": d.get("weekday", ""),
            "summary": f"共 {len(items)} 个安排：{head}{more}。",
            "tips": (["相邻日程时间较近，记得预留路程时间。"] if _has_tight(items) else []),
        })
    return out


def generate_briefing(by_day: List[Dict[str, Any]],
                      today: Optional[str] = None) -> Dict[str, Any]:
    """
    by_day: [{date, weekday, items:[{time,title,category}]}]（含空天）
    return: { briefs:[{date, weekday, summary, tips:[...]}], method:"llm"|"fallback" }
    """
    today = today or datetime.now().strftime("%Y-%m-%d")
    client = _client()
    if client is None:
        return {"briefs": _fallback(by_day), "method": "fallback"}

    try:
        resp = client.chat.completions.create(
            model="qwen-plus",
            max_tokens=900,
            messages=[
                {"role": "system", "content": _SYS},
                {"role": "user", "content": json.dumps({"today": today, "days": by_day},
                                                        ensure_ascii=False)},
            ],
        )
        raw = resp.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        arr = json.loads(raw.strip())

        # 用 by_day 的 weekday 回填，确保前端能显示星期
        wmap = {d["date"]: d.get("weekday", "") for d in by_day}
        for b in arr:
            b.setdefault("tips", [])
            b["weekday"] = wmap.get(b.get("date"), "")
        logger.info(f"简报 LLM 生成 {len(arr)} 天")
        return {"briefs": arr, "method": "llm"}
    except Exception as e:
        logger.warning(f"简报 LLM 失败，降级模板: {e}")
        return {"briefs": _fallback(by_day), "method": "fallback"}

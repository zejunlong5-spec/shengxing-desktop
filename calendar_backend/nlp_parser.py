"""
LLM 结构化解析器（主路径）。

将用户自然语言转为 ParseResult schema 对应的结构化数据。
失败时由调用方 fallback 到 intent.py + time_parser.py。
"""

import json
from datetime import datetime
from typing import Optional
from anthropic import Anthropic
from loguru import logger
from config import LLM_MODEL, LLM_TIMEOUT, LLM_MAX_TOKENS

client = Anthropic(timeout=LLM_TIMEOUT)   # 自动读取 ANTHROPIC_API_KEY 环境变量


def _build_station_hint() -> str:
    """从 STATION_MAP 生成车站提示文本，注入 LLM system prompt。"""
    try:
        from agenda.travel import STATION_MAP
        cities = []
        stations = []
        for key, (sta, _code) in STATION_MAP.items():
            if key.endswith("站"):
                stations.append(f"{key}={sta}")
            else:
                cities.append(f"{key}→{sta}")
        lines = ["城市→默认站: " + "，".join(sorted(cities))]
        if stations:
            lines.append("精确站名: " + "，".join(sorted(stations)))
        return "\n".join(lines)
    except Exception:
        return "（车站数据暂未加载）"


_SYSTEM = """
你是日历助手的 NLP 解析器，将用户指令解析为结构化 JSON。
今日：{today}（{weekday}）

输出严格遵循以下格式（纯 JSON，不含注释和 markdown）：
{{
  "intent":  "trip" | "add" | "query" | "delete" | "update",
  "trip":    {{ "from_station":"string"|null, "to_station":"string"|null, "from_city":"string"|null, "to_city":"string"|null, "date":"YYYY-MM-DD"|null, "dates":["YYYY-MM-DD"]|[], "time":"HH:MM"|null, "period":"am"|"pm"|"any"|null }},
  "add":     {{ "date":"YYYY-MM-DD"|null, "time":"HH:MM"|null, "title":"string", "description":"string" }},
  "query":   {{ "start_date":"YYYY-MM-DD"|null, "end_date":"YYYY-MM-DD"|null, "keyword":"string"|null }},
  "delete":  {{ "date":"YYYY-MM-DD"|null, "search_time":"HH:MM"|null, "keyword":"string" }},
  "update":  {{ "search_date":"YYYY-MM-DD"|null, "search_time":"HH:MM"|null, "keyword":"string", "new_date":"YYYY-MM-DD"|null, "new_time":"HH:MM"|null, "new_title":"string"|null }},
  "confidence": 0.0,
  "ambiguity": null
}}

规则：
- 仅填写与 intent 对应的字段，其他字段置为 null
- trip 意图：用户想查询/规划火车出行。识别关键词："从X到Y"、"查火车"、"高铁"、"订票"、"车次"。
  from_station/to_station：用户原文中提到的站名（如用户说"上海"填"上海"，说"上海虹桥"填"上海虹桥"）。
  from_city/to_city：对应的城市名（如站名"上海虹桥"→城市"上海"；用户只说城市名"北京"→城市"北京"）。
  period：用户提到"上午/早上/上午的"→"am"；"下午/晚上"→"pm"；未说明→"any"。
  time：用户明确说了具体时间（如"8点"）才填"HH:MM"，否则填 null。
- 日期基于今日计算；time 和 period 未说明时返回 null，不要猜
- **多天行程**：当用户提到"明后两天"、"今明两天"、"三天"、"未来N天"等多天表达时，
  将 dates 数组填入所有日期（如"明后两天"→dates:["<明天>","<后天>"]），date 字段填第一天
- 同一字段有歧义时（如"3号"不确定月份），在 ambiguity 中说明
- intent 不明确时默认 add

已知车站映射（用户提到这些名称时按此规则填写）：
{station_hint}
"""

_WEEKDAY_MAP = ["星期一","星期二","星期三","星期四","星期五","星期六","星期日"]


def parse_with_llm(text: str) -> dict:
    """
    调用 Claude API 将文本解析为结构化 dict。
    返回的 dict 与 schemas.ParseResult 字段对应。
    抛出异常由调用方处理（触发 fallback）。
    """
    now     = datetime.now()
    today   = now.strftime("%Y-%m-%d")
    weekday = _WEEKDAY_MAP[now.weekday()]

    resp = client.messages.create(
        model=LLM_MODEL,
        max_tokens=LLM_MAX_TOKENS,
        system=_SYSTEM.format(today=today, weekday=weekday,
                              station_hint=_build_station_hint()),
        messages=[{"role": "user", "content": text}]
    )

    # 筛选文本块（排除 thinking block）
    text_blocks = [b for b in resp.content if getattr(b, 'type', 'text') == 'text']
    if not text_blocks:
        raise RuntimeError("LLM 未返回文本内容")

    raw = text_blocks[0].text.strip()
    # 去除可能的 markdown fence
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    result = json.loads(raw.strip())
    result["method"] = "llm"
    logger.info(f"LLM 解析: intent={result.get('intent')} conf={result.get('confidence')}")
    return result


# ════════════════════════════════════════════════════════════════════════
# ── Day5 行程语音：Trip-only 解析器（与主语音识别类分开）─────────────
# ════════════════════════════════════════════════════════════════════════

_TRIP_ONLY_SYSTEM = """
你是出行助手的 NLP 解析器，专门将用户的出行/火车查询指令解析为结构化 JSON。
今日：{today}（{weekday}）

注意：用户的所有指令都应理解为出行规划意图（查火车、订票、规划行程）。
即使没有明确说"火车"或"高铁"，也按出行意图解析。

输出严格遵循以下格式（纯 JSON，不含注释和 markdown）：
{{
  "intent": "trip",
  "trip": {{
    "from_station": "string"|null,
    "to_station":   "string"|null,
    "from_city":    "string"|null,
    "to_city":      "string"|null,
    "date":         "YYYY-MM-DD"|null,
    "dates":        ["YYYY-MM-DD"]|[],
    "time":         "HH:MM"|null,
    "period":       "am"|"pm"|"any"|null
  }},
  "confidence": 0.0,
  "ambiguity": null
}}

规则：
- intent 始终为 "trip"，不要输出其他意图
- from_station/to_station：用户原文中提到的站名（如用户说"上海"填"上海"，说"上海虹桥"填"上海虹桥"）
- from_city/to_city：对应的城市名（如站名"上海虹桥"→城市"上海"；用户只说城市名"北京"→城市"北京"）
- 尽量从用户的话中提取起止地。常见模式：
  "从X到Y"、"X到Y的火车/高铁/票"、"去X"、"X出发去Y"、"订X到Y的票"
- 只有目的地时 to_station 填目的地，from_station 填 null（系统会自动补默认出发城市）
- 只有出发地时 from_station 填出发地，to_station 填 null
- period：用户提到"上午/早上/早晨"→"am"；"下午/晚上/傍晚"→"pm"；未说明→"any"
- time：用户明确说了具体时间（如"8点"、"三点"）才填"HH:MM"，否则填 null
- 日期基于今日计算；未说明时填 null
- **多天行程**：当用户提到"明后两天"、"今明两天"、"三天"、"未来N天"等多天表达时，
  将 dates 数组填入所有日期（如"明后两天"→dates:["<明天>","<后天>"]），date 字段填第一天
- 同一字段有歧义时在 ambiguity 中说明

已知车站映射（用户提到这些名称时按此规则填写）：
{station_hint}
"""


def parse_trip_with_llm(text: str) -> dict:
    """
    Trip-only LLM 解析器 —— 与主语音 parse_with_llm 使用不同的 system prompt，
    确保始终返回 trip 意图，不会误判为 add/query/delete/update。

    返回格式与 parse_with_llm 兼容：{ intent, trip:{...}, confidence, ambiguity, method }
    抛出异常由调用方处理（触发 fallback）。
    """
    now     = datetime.now()
    today   = now.strftime("%Y-%m-%d")
    weekday = _WEEKDAY_MAP[now.weekday()]

    resp = client.messages.create(
        model=LLM_MODEL,
        max_tokens=LLM_MAX_TOKENS,
        system=_TRIP_ONLY_SYSTEM.format(today=today, weekday=weekday,
                                        station_hint=_build_station_hint()),
        messages=[{"role": "user", "content": text}]
    )

    text_blocks = [b for b in resp.content if getattr(b, 'type', 'text') == 'text']
    if not text_blocks:
        raise RuntimeError("LLM 未返回文本内容")

    raw = text_blocks[0].text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    result = json.loads(raw.strip())
    result["method"] = "llm"
    # 强制 intent 为 trip（即使 LLM 输出异常）
    result["intent"] = "trip"
    logger.info(f"Trip LLM 解析: conf={result.get('confidence')} "
                f"from={result.get('trip',{{}}).get('from_station')} "
                f"to={result.get('trip',{{}}).get('to_station')}")
    return result

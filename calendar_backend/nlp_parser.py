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

_SYSTEM = """
你是日历助手的 NLP 解析器，将用户指令解析为结构化 JSON。
今日：{today}（{weekday}）

输出严格遵循以下格式（纯 JSON，不含注释和 markdown）：
{{
  "intent":  "add" | "query" | "delete" | "update",
  "add":     {{ "date":"YYYY-MM-DD"|null, "time":"HH:MM"|null, "title":"string", "description":"string" }},
  "query":   {{ "start_date":"YYYY-MM-DD"|null, "end_date":"YYYY-MM-DD"|null, "keyword":"string"|null }},
  "delete":  {{ "date":"YYYY-MM-DD"|null, "search_time":"HH:MM"|null, "keyword":"string" }},
  "update":  {{ "search_date":"YYYY-MM-DD"|null, "search_time":"HH:MM"|null, "keyword":"string", "new_date":"YYYY-MM-DD"|null, "new_time":"HH:MM"|null, "new_title":"string"|null }},
  "confidence": 0.0,
  "ambiguity": null
}}

规则：
- 仅填写与 intent 对应的字段，其他三个置为 null
- 日期基于今日计算；time 未说明时返回 null，不要猜
- 同一字段有歧义时（如"3号"不确定月份），在 ambiguity 中说明
- intent 不明确时默认 add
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
        system=_SYSTEM.format(today=today, weekday=weekday),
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

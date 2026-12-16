"""清理被模型误写进 content 的流式控制分片。

正常供应商把 tool_calls 放在 delta.tool_calls；个别兼容服务/模型会把整段
SSE chunk JSON 当正文返回。它不是给用户看的内容，也不能进入语音朗读。
"""
from __future__ import annotations

import json
import re
from typing import Any

# 只匹配具有明显响应控制字段的对象，避免误删用户询问的普通 JSON 示例。
_CONTROL_KEYS = ("finish_reason", "tool_calls", "reasoning_content")


def _looks_like_stream_chunk(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("object") in {"chat.completion.chunk", "chat.completion"}:
        return True
    if "finish_reason" in value and ("delta" in value or "choices" in value):
        return True
    delta = value.get("delta")
    if isinstance(delta, dict) and any(k in delta for k in _CONTROL_KEYS):
        return True
    choices = value.get("choices")
    if isinstance(choices, list):
        return any(
            isinstance(choice, dict)
            and (
                "delta" in choice
                or "message" in choice
                or "finish_reason" in choice
            )
            and (
                choice.get("finish_reason") is not None
                or (
                    isinstance(choice.get("delta"), dict)
                    and any(k in choice["delta"] for k in _CONTROL_KEYS)
                )
                or (
                    isinstance(choice.get("message"), dict)
                    and "tool_calls" in choice["message"]
                )
            )
            for choice in choices
        )
    return False


def strip_stream_control_json(text: str) -> str:
    """移除正文中混入的一个或多个控制块，保留其前后的正常人话。

    使用 JSONDecoder.raw_decode 按括号边界解析，不用贪婪正则吞掉相邻中文。
    无法确认是合法控制 JSON 的片段保持原样，避免破坏正常文本。
    """
    if not text or not any(key in text for key in ("finish_reason", "tool_calls", "reasoning_content")):
        return text or ""

    decoder = json.JSONDecoder()
    output: list[str] = []
    cursor = 0
    length = len(text)
    while cursor < length:
        start = text.find("{", cursor)
        if start < 0:
            output.append(text[cursor:])
            break
        output.append(text[cursor:start])
        try:
            value, end = decoder.raw_decode(text, start)
        except ValueError:
            # 不是合法 JSON：保留从这里开始的原文，继续找下一个对象没有意义，
            # 因为当前 '{' 可能只是普通文本；但其后若有明确控制块仍可单独处理。
            next_start = text.find("{", start + 1)
            if next_start < 0:
                output.append(text[start:])
                break
            output.append(text[start:next_start])
            cursor = next_start
            continue

        if _looks_like_stream_chunk(value):
            cursor = end
        else:
            output.append(text[start:end])
            cursor = end

    cleaned = "".join(output)
    # 控制块前后的中文句号/空白可能留下悬空标点，仅做温和整理。
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"([，,、；;：:])\s*(?=[。！？!?]|$)", "", cleaned.strip())
    return cleaned.strip()

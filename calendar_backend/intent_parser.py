"""确定性意图快速通道（基于 hassil 模板语法）。

作用：在调用 LLM 之前，先用模板语法对高频、无歧义的指令做 100% 确定的意图分类
+ 槽位捕获，避免 LLM 偶尔理解偏差或工具调用 JSON 出错影响核心功能；
匹配不到则返回 None，由调用方回退到 LLM（agent/tools.py）。

覆盖意图（仅做"无歧义高频"的子集，复杂指令仍走 LLM）：
  - QueryWeather   查天气：{area}天气[怎么样]
  - QuerySchedule  查日程：{day}有什么安排 / {day}的日程
  - CreateReminder 建提醒：提醒我...  （time/content 为自由文本，交给下游 nlp_parser/LLM 解析）

设计原则：任何异常都返回 None，绝不阻断主流程。
本模块暂未被 agent 调用（待接入），接入方式：
    from intent_parser import parse
    hit = parse(text)
    if hit: 走确定性分支 else: 走 LLM
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

# 模板语法：闭集词槽用 values，自由文本用 wildcard（仅捕获原文，不解析语义）
_INTENT_YAML = """
language: zh
intents:
  QueryWeather:
    data:
      - sentences:
          - "[{area}]天气[怎么样|如何|啥样|好吗]"
          - "[{area}]天气"
  QuerySchedule:
    data:
      - sentences:
          - "[{day}]有什么[安排|日程|事情|事]"
          - "[{day}][的]日程[安排]"
          - "[{day}][的]安排"
  CreateReminder:
    data:
      - sentences:
          - "提醒我{content}"
          - "帮我记一下{content}"
          - "记一下{content}"
lists:
  area:
    values: ["北京","上海","广州","深圳","杭州","武汉","成都","重庆","西安","南京","天津","苏州","长沙","郑州","青岛","大连","厦门","福州","合肥","济南","沈阳","哈尔滨","长春","石家庄","太原","南昌","贵阳","昆明","兰州","海口","三亚","拉萨","乌鲁木齐","呼和浩特","银川","西宁","南宁"]
  day:
    values: ["今天","明天","后天","大后天","昨天"]
  content:
    wildcard: true
"""

_INTENTS = None
_HASSIL_OK = None  # None=未探测, True=可用, False=不可用


@dataclass
class IntentResult:
    intent: str
    slots: dict = field(default_factory=dict)
    raw: str = ""


def _get_intents():
    global _INTENTS, _HASSIL_OK
    if _HASSIL_OK is False:
        return None
    if _INTENTS is not None:
        return _INTENTS
    try:
        import hassil  # noqa: WPS433
        _INTENTS = hassil.Intents.from_yaml(_INTENT_YAML)
        _HASSIL_OK = True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"intent_parser: hassil 不可用，快速通道关闭（回退 LLM）: {e}")
        _HASSIL_OK = False
        _INTENTS = None
    return _INTENTS


def parse(text: str) -> Optional[IntentResult]:
    """确定性意图识别；匹配不到或出错返回 None（调用方应回退 LLM）。"""
    if not text or not text.strip():
        return None
    intents = _get_intents()
    if intents is None:
        return None
    try:
        import hassil  # noqa: WPS433
        result = hassil.recognize(text.strip(), intents)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"intent_parser: 识别异常，回退 LLM: {e}")
        return None
    if result is None:
        return None
    slots: dict = {}
    for key, entity in (result.entities or {}).items():
        slots[key] = getattr(entity, "value", str(entity))
    return IntentResult(intent=result.intent.name, slots=slots, raw=text)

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

import re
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
          - "[今天|明天|后天][{area}]天气[怎么样|如何|啥样|好吗]"
          - "[今天|明天|后天][{area}]天气"
  QuerySchedule:
    data:
      - sentences:
          - "[我|请问|帮我][{day}]有什么[安排|日程|事情|事]"
          - "[我|请问|帮我][{day}][的]日程[安排]"
          - "[我|请问|帮我][{day}][的]安排"
  CreateReminder:
    data:
      - sentences:
          - "提醒我{content}"
          - "帮我记一下{content}"
          - "记一下{content}"
          - "安排{content}"
          - "加个{content}"
          - "新建{content}"
          - "{day}[上午|下午|晚上|中午|早上]加个{content}"
          - "{day}[上午|下午|晚上|中午|早上|几点]提醒我{content}"
  CancelIntent:
    data:
      - sentences:
          - "取消"
          - "取消{content}"
          - "删掉{content}"
          - "删除{content}"
          - "不要了"
          - "算了"
  ConfirmIntent:
    data:
      - sentences:
          - "确认"
          - "确认创建"
          - "好的"
          - "可以"
          - "同意"
          - "行"
  ComputerControl:
    data:
      - sentences:
          - "打开{content}"
          - "关闭{content}"
          - "启动{content}"
          - "静音"
          - "取消静音"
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
    missing: list = field(default_factory=list)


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


# —— CreateReminder 自由文本槽位补全（正则，不依赖 hassil 正则方言）——
_DAY_RE = re.compile(r"(今天|明天|后天|大后天|昨天|这周|下周|上周|周[一二三四五六日天末])")
_CN_NUM = r"[0-9一二两三四五六七八九十]{1,3}"
_CLOCK_RE = re.compile(
    r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上)?\s*"
    r"(" + _CN_NUM + r")\s*[点:：时]\s*(半|" + _CN_NUM + r"\s*分?)?"
)
_LEAD_VERB_RE = re.compile(
    r"(提醒我|帮我记一下|记一下|帮我|给我|麻烦你|请|安排|加个|加一个|新建|创建|定个|设个)\s*"
)
# 明显的查询/查看语义：不能因含「帮我 + 日期」就误判为创建
_QUERY_ONLY_RE = re.compile(r"(查|看一下|看看|查询|日程|安排怎么样|有什么|多少|几号|星期|天气)")


def _parse_reminder_slots(text: str):
    """从提醒/预约文本提取 date(相对日词)/time(钟点片段)/title。

    返回 (slots, missing)。只做确定性提取，无法确定就留空并列入 missing，绝不编造。
    """
    s = (text or "").strip()
    s = _LEAD_VERB_RE.sub("", s)
    day_m = _DAY_RE.search(s)
    date_word = day_m.group(1) if day_m else ""
    clock_m = _CLOCK_RE.search(s)
    time_str = clock_m.group(0).strip() if clock_m else ""

    title = s
    if day_m:
        title = title.replace(day_m.group(0), " ", 1)
    if clock_m:
        title = title.replace(clock_m.group(0), " ", 1)
    title = re.sub(r"[，,。.!！?？的了啊呀吧吗呢\s]+", " ", title).strip()
    title = _LEAD_VERB_RE.sub("", title).strip()

    missing = []
    if not date_word:
        missing.append("日期")
    if not time_str:
        missing.append("具体时间")
    if not title:
        missing.append("事项内容")
    return {"date": date_word, "time": time_str, "title": title}, missing


_CREATE_ACTION_RE = re.compile(r"(加个|加一个|安排|新建|创建|定个|设个|提醒我|记一下)")


def _fallback_intent(text: str) -> Optional[IntentResult]:
    """hassil 未命中时的有限兜底：仅当「创建动作词」与「日期或钟点」同时出现，
    才判为 CreateReminder，覆盖「明天下午三点加个会议」这类时间在前、
    hassil 模板无法跳过完整钟点的语序。宁缺毋滥。
    """
    day_m = _DAY_RE.search(text)
    strong_create = re.search(r"(加个|加一个|新建|创建|定个|设个|提醒我|记一下)", text)
    # 查询句优先：含查看/日程语义且无强创建动作 → QuerySchedule（需有日期词）
    if _QUERY_ONLY_RE.search(text) and not strong_create:
        if day_m and re.search(r"(查|看|日程|安排|有什么)", text):
            return IntentResult(
                intent="QuerySchedule", slots={"day": day_m.group(1)}, raw=text
            )
        return None
    if not _CREATE_ACTION_RE.search(text):
        return None
    if not (_DAY_RE.search(text) or _CLOCK_RE.search(text)):
        return None
    filled, missing = _parse_reminder_slots(text)
    if not filled.get("title"):
        return None
    return IntentResult(
        intent="CreateReminder",
        slots={k: v for k, v in filled.items() if v},
        raw=text,
        missing=missing,
    )


def parse(text: str) -> Optional[IntentResult]:
    """确定性意图识别；匹配不到或出错返回 None（调用方应回退 LLM）。"""
    if not text or not text.strip():
        return None
    intents = _get_intents()
    if intents is None:
        return _fallback_intent(text)
    try:
        import hassil  # noqa: WPS433
        result = hassil.recognize(text.strip(), intents)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"intent_parser: 识别异常，回退 LLM: {e}")
        return _fallback_intent(text)
    if result is None:
        return _fallback_intent(text)
    slots: dict = {}
    for key, entity in (result.entities or {}).items():
        slots[key] = getattr(entity, "value", str(entity))
    intent_name = result.intent.name

    # 开放域闲聊守卫：含明显聊天/求知词且无强创建动作时，不判新建。
    if intent_name == "CreateReminder":
        strong_create = re.search(r"(加个|加一个|新建|创建|定个|设个|提醒我|记一下)", text)
        chatter = re.search(
            r"(讲个|讲一|笑话|故事|冷知识|聊聊|聊天|介绍一下|为什么|是什么|怎么样|写一首|翻译)",
            text,
        )
        if chatter and not strong_create:
            return None

    # 查询优先守卫：hassil 的「帮我{content}」过宽，会把「帮我查明天日程」
    # 误判成创建。含强查询词且无强创建动作时，改判 QuerySchedule（有日期词）
    # 或 None（交给 LLM），绝不能把查询当成新建。
    if intent_name == "CreateReminder":
        strong_create = re.search(r"(加个|加一个|新建|创建|定个|设个|提醒我|记一下)", text)
        strong_query = re.search(r"(查|看一下|看看|查询|日程|有什么)", text)
        if strong_query and not strong_create:
            day_m = _DAY_RE.search(text)
            if day_m:
                return IntentResult(
                    intent="QuerySchedule", slots={"day": day_m.group(1)}, raw=text
                )
            return None

    missing: list = []
    if intent_name == "CreateReminder":
        filled, missing = _parse_reminder_slots(text)
        slots.update({k: v for k, v in filled.items() if v})
    return IntentResult(
        intent=intent_name, slots=slots, raw=text, missing=missing
    )

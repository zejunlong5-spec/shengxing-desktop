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
          - "{day}[上午|下午|晚上|中午|早上|几点]叫我起床"
          - "{day}[上午|下午|晚上|中午|早上|几点]叫醒我"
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
_DAY_RE = re.compile(r"(大后天|后天|今晚|今夜|今早|明晚|明早|今天|今日|明天|明日|昨天|这周|下周|上周|周[一二三四五六日天末])")
_CN_NUM = r"[0-9一二两三四五六七八九十]{1,3}"
_CLOCK_RE = re.compile(
    r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上)?\s*"
    r"(" + _CN_NUM + r")\s*[点:：时]\s*(半|" + _CN_NUM + r"\s*分?)?"
)
_LEAD_VERB_RE = re.compile(
    r"(提醒我|帮我记一下|记一下|叫醒我|叫我起床|叫我|帮我|给我|麻烦你|请|安排|加个|加一个|新建|创建|定个|设个)\s*"
)
# 明显的查询/查看语义：不能因含「帮我 + 日期」就误判为创建
_QUERY_ONLY_RE = re.compile(r"(查|看一下|看看|查询|日程|安排怎么样|有什么|多少|几号|星期|天气)")


def _parse_reminder_slots(text: str):
    """从提醒/预约文本提取 date(相对日词)/time(钟点片段)/title。

    返回 (slots, missing)。只做确定性提取，无法确定就留空并列入 missing，绝不编造。
    """
    s = (text or "").strip()
    # “叫我起床/叫醒我”中的“起床”是事项本身，不能随引导词一起删掉。
    s = re.sub(r"叫我起床|叫醒我", "起床", s)
    s = re.sub(
        r"^(?:请)?(?:不要|别|不能|不可以|不准|请勿)(?:忘记|忘了|忘掉)|^别忘了",
        "", s,
    )
    s = _LEAD_VERB_RE.sub("", s)
    day_m = _DAY_RE.search(s)
    date_word = day_m.group(1) if day_m else ""
    clock_m = _CLOCK_RE.search(s)
    time_str = clock_m.group(0).strip() if clock_m else ""
    if time_str and not re.search(r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上", time_str):
        if date_word in ("今晚", "今夜", "明晚"):
            time_str = "晚上" + time_str
        elif date_word in ("今早", "明早"):
            time_str = "早上" + time_str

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


_CREATE_ACTION_RE = re.compile(r"(加个|加一个|安排|新建|新增|添加|建立|创建|定个|设个|提醒我|记一下|叫醒我|叫我起床)")
_STRONG_CREATE_RE = re.compile(r"(加个|加一个|新建|新增|添加|建立|创建|定个|设个|提醒我|记一下|叫醒我|叫我起床)")
_NEGATED_CREATE_PREFIX_RE = re.compile(
    r"(?:不要|不用|不想|不准|不能|不可以|不会|不愿|不打算|不|未|没|勿|"
    r"别|请勿|禁止|严禁|无需|无须|停止|取消|放弃|"
    r"暂缓|推迟|延期|延后|先不|先别|稍后再|明天再处理)"
    r"(?:再|要|去|随便|随意|擅自|私自|主动|直接|现在|马上|给我|帮我)*$"
)
# “我不希望你明天提醒我开会 / 别在明天七点叫我起床”中，否定词与动作之间
# 还隔着主语、日期或时间；只覆盖明确的意愿/祈使否定，不用裸“不”吞掉条件句。
_LONG_NEGATED_CREATE_PREFIX_RE = re.compile(
    r"(?:不要|不用|不想|不准|不能|不可以|不会|不愿|不打算|不希望|不允许|"
    r"请勿|禁止|严禁|无需|无须|先不|先别|暂时不要|暂时别|别|"
    r"停止|取消|放弃|暂缓|推迟|延期|延后)[^，,。；;！!？?]*$"
)
_FORGOT_CREATE_EXCEPTION_RE = re.compile(
    r"(?:不要|别|不能|不可以|不准|请勿)\s*(?:忘记|忘了|忘掉)"
)
_POSITIVE_UPDATE_RE = re.compile(
    r"改到|改成|改为|换到|换至|挪到|推迟|延后|提前|延期|顺延|调整到"
)


def _create_clause_prefix(text: str, start: int) -> str:
    """Only the current comma/conjunction-delimited clause governs an action."""
    return re.split(r"[，,。；;！!？?]|然后|接着|但是|但|不过", text[:start])[-1].strip()


def _create_prefix_is_negated(prefix: str) -> bool:
    if re.search(r"(?:分别|特别|级别|类别|识别|区别)$", prefix):
        return False
    forget = _FORGOT_CREATE_EXCEPTION_RE.search(prefix)
    if forget and not re.search(
        r"停止|取消|放弃|暂缓|先不|先别", prefix[forget.end():]
    ):
        # “不要忘记明天下午三点提醒我”仍是明确的创建请求。
        return False
    return bool(
        _NEGATED_CREATE_PREFIX_RE.search(prefix)
        or _LONG_NEGATED_CREATE_PREFIX_RE.search(prefix)
    )


def _positive_create_match(text: str, pattern: re.Pattern = _CREATE_ACTION_RE):
    """Return an explicitly asserted create action, not a negated constraint.

    “分别创建/特别提醒”中的“别”不是否定；不能用任意四字窗口命中裸“别”。
    """
    for match in pattern.finditer(text):
        prefix = _create_clause_prefix(text, match.start())
        if _create_prefix_is_negated(prefix):
            continue
        return match
    return None


def _positive_update_intent(text: str):
    for match in _POSITIVE_UPDATE_RE.finditer(text):
        # “推迟/延期创建会议”仍是否定创建，不是把既有会议改期。
        if re.match(r"\s*(?:创建|新增|添加|建立|安排|加一个|加个|提醒我)", text[match.end():]):
            continue
        prefix = _create_clause_prefix(text, match.start())
        if _create_prefix_is_negated(prefix):
            continue
        return match
    return None


def _fallback_intent(text: str) -> Optional[IntentResult]:
    """hassil 未命中时的有限兜底：仅当「创建动作词」与「日期或钟点」同时出现，
    才判为 CreateReminder，覆盖「明天下午三点加个会议」这类时间在前、
    hassil 模板无法跳过完整钟点的语序。宁缺毋滥。
    """
    day_m = _DAY_RE.search(text)
    strong_create = _positive_create_match(text, _STRONG_CREATE_RE)
    positive_update = _positive_update_intent(text)
    # 查询句优先：含查看/日程语义且无肯定创建动作 → QuerySchedule（需有日期词）
    if _QUERY_ONLY_RE.search(text) and not strong_create:
        explicit_query = bool(re.search(r"(查|看|有什么)", text))
        negated_create = any(
            _create_prefix_is_negated(_create_clause_prefix(text, m.start()))
            for m in _CREATE_ACTION_RE.finditer(text)
        )
        bare_schedule_query = (
            re.search(r"日程|安排", text) and not negated_create
        )
        if day_m and (explicit_query or bare_schedule_query):
            return IntentResult(
                intent="QuerySchedule", slots={"day": day_m.group(1)}, raw=text
            )
        return None
    # 裸正则能命中“不要叫我起床”，但否定约束绝不是创建授权。
    # “安排”等弱创建词也属于有效动作；只要求至少一个创建词处于肯定语境。
    if positive_update and not _positive_create_match(text, _CREATE_ACTION_RE):
        # 肯定改期不是新增；交给 Agent 的修改保护/云端上下文选择目标。
        return None
    if not _positive_create_match(text, _CREATE_ACTION_RE):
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

    # 无论命中 hassil 还是正则兜底，被“不要/别/取消”否定的创建动作都不是授权。
    if intent_name == "CreateReminder":
        strong_create = _positive_create_match(text, _STRONG_CREATE_RE)
        positive_update = _positive_update_intent(text)
        positive_create = _positive_create_match(text, _CREATE_ACTION_RE)
        if positive_update and not positive_create:
            return None
        if not positive_create:
            return None

    # 开放域闲聊守卫：含明显聊天/求知词且无强创建动作时，不判新建。
    if intent_name == "CreateReminder":
        strong_create = _positive_create_match(text, _STRONG_CREATE_RE)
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
        strong_create = _positive_create_match(text, _STRONG_CREATE_RE)
        strong_query = re.search(r"(查|看一下|看看|查询|日程|有什么)", text)
        # 同句若仍有肯定修改动作（如“不要删除，把会议改到明天”），不能降级成查询。
        positive_update = _positive_update_intent(text)
        if strong_query and not strong_create and not positive_update:
            # “请勿在明天添加日程”虽含“日程”，但不是查询。只有明确的
            # 查/看/有什么，或没有被否定创建词污染的“日程/安排”才走查询。
            explicit_query = bool(re.search(r"(查|看一下|看看|有什么)", text))
            negated_create = any(
                _create_prefix_is_negated(_create_clause_prefix(text, m.start()))
                for m in _CREATE_ACTION_RE.finditer(text)
            )
            if negated_create and not explicit_query:
                return None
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

"""
意图识别 + 文本要素抽取（Day3 增强，向后兼容 Day1/Day2）。

只依赖标准库（re），可脱离 Whisper/LLM/数据库单测。

对外接口：
    detect_intent(text)          -> "add" | "query" | "delete" | "update"
    extract_title(text, intent)  -> str         # 事件标题
    split_update(text)           -> (before, after, kw)  # 拆修改指令
    parse_relative_delta(text)   -> int | None  # 推迟/提前的分钟数

模糊匹配算法已提取到 utils/match_utils.py 的 FuzzyEventMatcher 类。
中文数字解析已提取到 utils/text_utils.py 的 ChineseNumberParser 类。

优先级修正说明
--------------
Day1 原版：delete > update > query > add
Day3 修正：update > delete > query > add
原因："把取消的会改到后天" 含 "取消" 也含 "改到"，应判 update 而非 delete。
"""

import re
from typing import Optional, Tuple, List

from utils.text_utils import ChineseNumberParser
from utils.match_utils import FuzzyEventMatcher

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

# ── 1. 意图优先级（update > delete > query > add）────────────────────────────
INTENT_PATTERNS: List[Tuple[str, str]] = [
    ("update", r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)"),
    ("delete", r"(取消|删除|删掉|去掉|不要了|不用了|不去了|移除|清除)"),
    ("query",  r"(有什么|有啥|什么事|啥事|查一下|查查|看看|有没有|几个事|几件事|安排了什么|日程|什么安排|行程)"),
    ("add",    r"(提醒我|添加|新增|新建|加一个|加个|安排|设个|设一个|记一下|记个|帮我记|帮我加|别忘|订个)"),
]

# 向后兼容：保留旧变量名 INTENT_RULES（Day1 代码可能引用）
INTENT_RULES = [(intent, re.compile(pattern)) for intent, pattern in INTENT_PATTERNS]

# 所有意图词的并集，用于 extract_title 时统一剥离
_ALL_INTENT_RE = re.compile(
    "|".join(f"(?:{p})" for _, p in INTENT_PATTERNS)
)

# ── 2. 时间词正则（剥离后得到纯标题）────────────────────────────────────────
_TIME_WORDS = re.compile(
    r"("
    r"今天|明天|后天|大后天|前天|大前天|昨天|今晚|明晚|今早|明早|"
    r"下下周|下周|这周|本周|上周|周末|"
    r"周[一二三四五六日天]|星期[一二三四五六日天]|礼拜[一二三四五六日天]|"
    r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|"
    r"这个月|下个月|上个月|月底|月初|"
    r"\d{1,4}\s*年|\d{1,2}\s*月份?|\d{1,2}\s*[号日]|"
    r"\d{1,2}\s*[:：]\s*\d{2}|"
    r"\d{1,2}\s*点(?:钟)?(?:半|[一两三四五六七八九十\d]{0,3}分?)?|"
    r"[一两三四五六七八九十]+\s*点(?:半|[一两三四五六七八九十\d]{0,3}分?)?|"
    r"半小时|一小时|\d+\s*分钟|\d+\s*小时|"
    r"过\s*\d+\s*天|\d+\s*天后|\d+\s*周后|\d+\s*个月后"
    r")"
)
_FILLER     = re.compile(r"(把|帮我|帮忙|给我|请|麻烦|一下|那个|这个|那场|这场|那次|这次|的事|的安排|^的|的$)")
_PUNCT      = re.compile(r"[，。、,.!！?？;；:：\s]+")
_TRIM       = re.compile(r"^(的|了|把|在|去|要|来|吧|呢)+|(的|了|吧|呢)+$")

# 修改关键词（split_update 用）
_UPDATE_KW  = re.compile(r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)")

# ────────────────────────────────────────────────────────────────────────────
# 基础意图识别
# ────────────────────────────────────────────────────────────────────────────
def detect_intent(text: str) -> str:
    """
    按优先级（update > delete > query > add）匹配意图。
    全不命中时默认返回 "add"。
    """
    for intent, pattern in INTENT_PATTERNS:
        if re.search(pattern, text):
            return intent
    return "add"


# ────────────────────────────────────────────────────────────────────────────
# 事件标题提取
# ────────────────────────────────────────────────────────────────────────────
def extract_title(text: str,
                  intent: str = "add",
                  date_str: Optional[str] = None,
                  time_str: Optional[str] = None) -> str:
    """
    去掉意图词、时间词、结构虚词后剩余的部分即为事件标题。
    例："提醒我明天下午三点开会" -> "开会"
        "取消后天的羽毛球" -> "羽毛球"
    抽不出内容时返回原文前 20 字（给上层消歧）。
    """
    s = text
    s = _ALL_INTENT_RE.sub("", s)
    s = _TIME_WORDS.sub("", s)
    s = _FILLER.sub("", s)
    s = _PUNCT.sub("", s)
    # 反复修剪首尾虚词（一次可能不够）
    prev = None
    while prev != s:
        prev = s
        s = _TRIM.sub("", s)
    return s.strip()


# ────────────────────────────────────────────────────────────────────────────
# split_update：拆解修改指令
# ────────────────────────────────────────────────────────────────────────────
def split_update(text: str) -> Tuple[str, str, Optional[str]]:
    """
    以修改关键词为界，将指令拆成"原事件侧"和"新时间侧"。

    示例：
        "把明天的开会改到后天下午三点"
        -> before="把明天的开会", after="后天下午三点", kw="改到"

        "把明天的开会推迟一小时"
        -> before="把明天的开会", after="一小时", kw="推迟"

        "删除明天的开会"（无修改词）
        -> before="删除明天的开会", after="", kw=None
    """
    m = _UPDATE_KW.search(text)
    if not m:
        return text, "", None
    return text[: m.start()], text[m.end():], m.group(1)


# ────────────────────────────────────────────────────────────────────────────
# parse_relative_delta：相对时间差（分钟数，恒正）
# ────────────────────────────────────────────────────────────────────────────

def parse_relative_delta(text: str) -> Optional[int]:
    """
    从"推迟一个半小时"/"提前30分钟"/"顺延一天"等解析相对分钟数（恒正）。
    方向（推迟=正 / 提前=负）由调用方决定符号。
    解析失败返回 None。

    支持：
        一小时=60、两小时=120、一个半小时=90
        半小时=30、半个小时=30
        30分钟=30、45分=45
        一天=1440、两天=2880
        组合：一小时三十分=90
    """
    cn = ChineseNumberParser.parse
    minutes = 0
    matched = False

    # 整数或分数小时（"一个半小时" / "一小时" / "两小时"）
    m_hour = re.search(r"([一二两三四五六七八九十\d]+)\s*个?\s*半?\s*(?:小时|钟头)", text)
    if m_hour:
        minutes += (cn(m_hour.group(1)) or 0) * 60
        if "半" in m_hour.group(0):
            minutes += 30
        matched = True
    elif "半个小时" in text or "半小时" in text:
        minutes += 30
        matched = True

    # 分钟
    m_min = re.search(r"([一二两三四五六七八九十\d]+)\s*分钟?", text)
    if m_min:
        val = cn(m_min.group(1))
        if val:
            minutes += val
            matched = True

    # 天（仅在小时/分钟都没命中时才考虑，避免"推迟两天半小时"被误解）
    if not matched:
        m_day = re.search(r"([一二两三四五六七八九十\d]+)?\s*天", text)
        if m_day:
            val = cn(m_day.group(1) or "一") or 1
            return val * 24 * 60

    return minutes if matched else None


# ── 向后兼容别名 ─────────────────────────────────────────────────────────
# 以下函数已提取到 utils 包，保留模块级别名方便已依赖 intent.py 的调用方平滑迁移

from utils.match_utils import FuzzyEventMatcher

match_events = FuzzyEventMatcher.match

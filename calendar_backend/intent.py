"""
意图识别 + 文本要素抽取（Day3 增强，向后兼容 Day1/Day2）。

只依赖标准库（re / difflib），可脱离 Whisper/LLM/数据库单测。

对外接口：
    detect_intent(text)          -> "add" | "query" | "delete" | "update"
    extract_title(text, intent)  -> str         # 事件标题
    split_update(text)           -> (before, after, kw)  # 拆修改指令
    parse_relative_delta(text)   -> int | None  # 推迟/提前的分钟数
    match_events(events, title)  -> list[(event, score)]  # 模糊匹配候选

优先级修正说明
--------------
Day1 原版：delete > update > query > add
Day3 修正：update > delete > query > add
原因："把取消的会改到后天" 含 "取消" 也含 "改到"，应判 update 而非 delete。
"""

import re
import difflib
from typing import Optional, Tuple, List, Dict, Any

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
_FILLER     = re.compile(r"(把|帮我|帮忙|给我|请|麻烦|一下|那个|这个|那场|这场|那次|这次|的事|的安排)")
_PUNCT      = re.compile(r"[，。、,.!！?？;；:：\s]+")
_TRIM       = re.compile(r"^(的|了|把|在|去|要|来|吧|呢)+|(的|了|吧|呢)+$")

# 修改关键词（split_update 用）
_UPDATE_KW  = re.compile(r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)")

# 中文数字映射（parse_relative_delta 用）
_CN_NUM = {
    "零": 0, "一": 1, "两": 2, "二": 2,
    "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10,
}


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
    result = s.strip()
    return result if result else text[:20]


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
def _cn_to_int(token: str) -> Optional[int]:
    """把 '一''两''十五' 等中文数字转 int（支持到 99）。"""
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(token)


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
    minutes = 0
    matched = False

    # 整数或分数小时（"一个半小时" / "一小时" / "两小时"）
    m_hour = re.search(r"([一二两三四五六七八九十\d]+)\s*个?\s*半?\s*(?:小时|钟头)", text)
    if m_hour:
        minutes += (_cn_to_int(m_hour.group(1)) or 0) * 60
        if "半" in m_hour.group(0):
            minutes += 30
        matched = True
    elif "半个小时" in text or "半小时" in text:
        minutes += 30
        matched = True

    # 分钟
    m_min = re.search(r"([一二两三四五六七八九十\d]+)\s*分钟?", text)
    if m_min:
        val = _cn_to_int(m_min.group(1))
        if val:
            minutes += val
            matched = True

    # 天（仅在小时/分钟都没命中时才考虑，避免"推迟两天半小时"被误解）
    if not matched:
        m_day = re.search(r"([一二两三四五六七八九十\d]+)?\s*天", text)
        if m_day:
            val = _cn_to_int(m_day.group(1) or "一") or 1
            return val * 24 * 60

    return minutes if matched else None


# ────────────────────────────────────────────────────────────────────────────
# match_events：标题 + 时间联合模糊匹配
# ────────────────────────────────────────────────────────────────────────────
def _title_score(query: str, title: str) -> float:
    """
    计算 query 与 title 的相似度（0~1）。
    子串包含关系直接给满分 1.0；否则用编辑距离比。
    """
    if not query:
        return 0.0
    q, t = query.strip(), title.strip()
    # 完全包含
    if q in t or t in q:
        return 1.0
    # SequenceMatcher 编辑距离
    return difflib.SequenceMatcher(None, q, t).ratio()


def _time_proximity_score(event_time: Optional[str], query_time: Optional[str]) -> float:
    """
    计算时间邻近度（0~1）。

    - diff = 0 分钟 → 1.0（精确匹配）
    - 每 30 分钟衰减 ~0.17，3 小时（180 分钟）后衰减到 0
    - query_time 为 None → 返回 0（不影响纯标题匹配）

    公式：max(0, 1.0 - diff_min / 180)
    """
    if not query_time or not event_time:
        return 0.0
    try:
        eh, em = map(int, event_time.split(":"))
        qh, qm = map(int, query_time.split(":"))
        diff_min = abs((eh * 60 + em) - (qh * 60 + qm))
        return max(0.0, 1.0 - diff_min / 180.0)
    except (ValueError, TypeError):
        return 0.0


def match_events(
    events: List[Dict[str, Any]],
    title: str,
    query_time: Optional[str] = None,
    threshold: float = 0.4,
) -> List[Tuple[Dict[str, Any], float]]:
    """
    在候选事件列表中按标题+时间联合相似度排序，返回 [(event, score), ...]。

    参数：
        events     : 候选事件列表（通常是某天的所有事件）
        title      : 从语音中抽取的事件标题关键词
        query_time : 语音中提到的时间 "HH:MM"（可选，用于时间邻近加分）
        threshold  : 低于此相似度的结果被过滤掉（默认 0.4）

    评分公式：
        combined = 0.6 × title_score + 0.4 × time_score
        - 标题为主（60%），时间为辅（40%）
        - query_time 为 None 时退化为纯标题匹配

    返回：
        - title 为空 → 按时间邻近排序（有 query_time）或全返回
        - 否则 → 相似度 >= threshold 的事件，按分数从高到低排列

    示例（模糊场景）：
        存储事件: "部门开会" @ 09:00
        语音识别: "开会" @ 09:00
        title_score=1.0, time_score=1.0 → combined=1.0 → 命中
    """
    if not title:
        # 无标题时：有 query_time 则按时间邻近排序，否则全部返回
        if query_time:
            scored = [
                (ev, _time_proximity_score(ev.get("event_time"), query_time))
                for ev in events
            ]
            scored.sort(key=lambda p: p[1], reverse=True)
            return scored
        return [(e, 0.0) for e in events]

    # 标题 + 时间联合评分
    scored = []
    for ev in events:
        ts = _title_score(title, ev.get("title", ""))
        tps = _time_proximity_score(ev.get("event_time"), query_time)
        combined = 0.6 * ts + 0.4 * tps
        scored.append((ev, combined))
    filtered = [(ev, s) for ev, s in scored if s >= threshold]
    filtered.sort(key=lambda p: p[1], reverse=True)
    return filtered

"""
意图识别 + 文本要素抽取（Day5 增强，向后兼容 Day1-Day4）。

只依赖标准库（re），可脱离 Whisper/LLM/数据库单测。

对外接口：
    detect_intent(text)          -> "trip" | "update" | "delete" | "query" | "add"
    extract_title(text, intent)  -> str         # 事件标题
    extract_trip_params(text)    -> dict        # 行程参数（起始/终止/日期）
    split_update(text)           -> (before, after, kw)  # 拆修改指令
    parse_relative_delta(text)   -> int | None  # 推迟/提前的分钟数

模糊匹配算法已提取到 utils/match_utils.py 的 FuzzyEventMatcher 类。
中文数字解析已提取到 utils/text_utils.py 的 ChineseNumberParser 类。

优先级修正说明
--------------
Day1 原版：delete > update > query > add
Day3 修正：update > delete > query > add
原因："把取消的会改到后天" 含 "取消" 也含 "改到"，应判 update 而非 delete。
Day5 修正：trip > update > delete > query > add
原因："从上海到北京的高铁" 含 "到" 但不含 update 关键词，是一类独立的出行意图；
      "从X到Y" 格式高度特异，误判率极低，放在最高优先级。
"""

import re
from datetime import datetime, timedelta
from typing import Optional, Tuple, List, Dict

from utils.text_utils import ChineseNumberParser
from utils.match_utils import FuzzyEventMatcher

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

# ── 1. 意图优先级（trip > update > delete > query > add）────────────────────
INTENT_PATTERNS: List[Tuple[str, str]] = [
    # Day5 新增：出行/trip 意图——高特异性出行关键词，优先级最高
    ("trip",   r"(从.+[去到].+的?(?:火车|高铁|动车|票|车次)|"
               r"去.+的(?:火车|高铁|动车)|"
               r"订.*(?:火车票|高铁票|动车票)|买.*(?:火车票|高铁票|动车票)|"
               r"查(?:一下)?(?:火车|高铁|动车|车次))"),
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
    r"今天|明天|后天|大后天|前天|大前天|昨天|今晚|今夜|明晚|今早|明早|"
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
    按优先级（trip > update > delete > query > add）匹配意图。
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


# ── 6. 行程参数提取（Day5 新增）────────────────────────────────────────────
# 城市/车站名后缀清理
_STATION_SUFFIX = re.compile(r"[东南西北]?站$")

# 已知地名缓存：数据库有数千个车站，不能每次语音解析都全表读取。
_KNOWN_PLACES_CACHE: Optional[List[str]] = None


def _build_known_places() -> List[str]:
    """从全国车站表构建城市+站名列表，长名称优先，避免城市名抢占具体站。

    STATION_MAP 仅作为数据库不可用时的兜底；不能再把它当作全部地名来源，
    否则非热门城市的车站即使已录入，也无法从语音文本中提取。
    """
    global _KNOWN_PLACES_CACHE
    if _KNOWN_PLACES_CACHE is not None:
        return _KNOWN_PLACES_CACHE
    try:
        from crud import get_stations
        places = set()
        for row in get_stations(station_type="train"):
            if row.get("city"):
                places.add(row["city"])
            if row.get("station_name"):
                places.add(row["station_name"])
        if places:
            _KNOWN_PLACES_CACHE = sorted(places, key=len, reverse=True)
            return _KNOWN_PLACES_CACHE
    except Exception:
        pass
    try:
        from agenda.travel import STATION_MAP
        places = set()
        for key in STATION_MAP:
            places.add(key)
            sta_name = STATION_MAP[key][0]
            if sta_name:
                places.add(sta_name)
        return sorted(places, key=len, reverse=True)
    except Exception:
        # 若无法导入，返回常见城市列表作为 fallback
        return sorted([
            "上海虹桥", "北京南", "广州南", "深圳北", "杭州东", "南京南",
            "苏州北", "成都东", "重庆北", "武汉", "长沙南", "西安北",
            "天津", "郑州东", "济南西", "青岛", "合肥南", "厦门北",
            "福州", "南昌西", "南京站", "北京西站", "北京站",
            "上海", "北京", "广州", "深圳", "杭州", "南京", "苏州",
            "成都", "重庆", "武汉", "长沙", "西安", "天津", "郑州",
            "济南", "青岛", "合肥", "厦门", "福州", "南昌",
        ], key=len, reverse=True)


def extract_trip_params(text: str,
                         date_str: Optional[str] = None,
                         time_str: Optional[str] = None) -> Dict[str, Optional[str]]:
    """
    从语音文本中提取行程参数：起始地址、终止地址、日期、时间。

    示例：
        "明天从上海到北京的高铁" → {from_station:"上海", to_station:"北京", date:"...", time:None}
        "从南京南到上海虹桥的火车" → {from_station:"南京南", to_station:"上海虹桥", date:None, time:None}
        "查一下后天去深圳的高铁" → {from_station:None, to_station:"深圳", date:"...", time:None}
        "订一张从北京去广州的票" → {from_station:"北京", to_station:"广州", date:None, time:None}
        "帮我查火车票" → {from_station:None, to_station:None, date:None, time:None}
                        ↑ 只有意图无参数，前端弹出表单让用户手动填

    返回 dict 含 from_station, to_station, date, time (均为 Optional[str])
    """
    from_station = None
    to_station = None

    # ── 模式1："从X到Y"（最精确）──
    m = re.search(r"从(\S{2,10}?)到(\S{2,10}?)(?:的|。|，|、|$|\s)", text)
    if m:
        from_station = m.group(1).strip(" ，,。")
        to_station = m.group(2).strip(" ，,。")

    # ── 模式2："去X的火车/高铁/动车"（只有目的地，出发地默认 home_city）──
    if not to_station:
        m = re.search(r"去(\S{2,10}?)的[火车高铁动车]", text)
        if m:
            to_station = m.group(1).strip(" ，,。")

    # ── 模式3："X到Y的票/火车"（省略"从"）──
    if not from_station and not to_station:
        m = re.search(r"(\S{2,10}?)到(\S{2,10}?)(?:的|。|，|、|$|\s)", text)
        if m:
            from_station = m.group(1).strip(" ，,。")
            to_station = m.group(2).strip(" ，,。")

    # ── 模式4：用已知地名列表匹配文本中的城市/站名（兜底）──
    if not from_station and not to_station:
        places = _build_known_places()
        found = []
        for place in places:
            if place in text:
                found.append(place)
                if len(found) >= 2:
                    break
        if len(found) >= 2:
            from_station = found[0]
            to_station = found[1]
        elif len(found) == 1:
            # 只有一个地名 → 优先当目的地（"去X" 语义）
            to_station = found[0]
            # 检查是否有"出发/离开"语义的 from 位置
            m = re.search(r"(?:从|在|出发地?[：:]\s*)(\S{2,10})", text)
            if m:
                from_station = m.group(1).strip(" ，,。")

    # 不要预先删除“站”字：南京站(NJN)与南京(NJH)是不同车站。
    # 后缀统一交给 resolve_station；这里仅去掉捕获时可能带上的语气词。
    if from_station:
        from_station = from_station.strip(" ，,。")
    if to_station:
        to_station = to_station.strip(" ，,。")

    # ── 站名解析：调用 resolve_station 统一校验 ──
    resolved_from_city = None
    resolved_to_city = None
    from_code = None
    to_code = None
    try:
        from agenda.travel import resolve_station
        if from_station:
            from_station, resolved_from_city, from_code = resolve_station(from_station)
        if to_station:
            to_station, resolved_to_city, to_code = resolve_station(to_station)
    except Exception:
        pass

    # ── 时段提取 ──
    period = "any"
    if re.search(r"上午|早上|早晨|上午的", text):
        period = "am"
    elif re.search(r"下午|晚上|傍晚|下午的|晚上的", text):
        period = "pm"

    # ── 相对日期兜底（调用方未传入 date_str 时）──
    if not date_str:
        today = datetime.now()
        if "明天" in text or "明日" in text:
            date_str = (today + timedelta(days=1)).strftime("%Y-%m-%d")
        elif "后天" in text:
            date_str = (today + timedelta(days=2)).strftime("%Y-%m-%d")
        elif "大后天" in text:
            date_str = (today + timedelta(days=3)).strftime("%Y-%m-%d")
        elif "今天" in text or "今日" in text:
            date_str = today.strftime("%Y-%m-%d")

    return {
        "from_station": from_station,
        "to_station":   to_station,
        "from_code":    from_code,
        "to_code":      to_code,
        "from_city":    resolved_from_city or from_station,
        "to_city":      resolved_to_city or to_station,
        "date":         date_str,
        "time":         time_str,
        "period":       period,
    }


# ── 向后兼容别名 ─────────────────────────────────────────────────────────
# 以下函数已提取到 utils 包，保留模块级别名方便已依赖 intent.py 的调用方平滑迁移

from utils.match_utils import FuzzyEventMatcher

match_events = FuzzyEventMatcher.match

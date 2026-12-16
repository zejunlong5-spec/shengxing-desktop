import re
from datetime import datetime, date, timedelta
from typing import Optional, Tuple
import dateparser
from loguru import logger

try:
    from borax.calendars.festivals2 import FestivalLibrary
    _festival_lib = FestivalLibrary.load_builtin()
    FESTIVAL_AVAILABLE = True
except ImportError:
    FESTIVAL_AVAILABLE = False

TIME_KEYWORDS = {
    "凌晨":"03:00","清晨":"06:00","早晨":"07:00","早上":"08:00",
    "上午":"09:00","中午":"12:00","下午":"14:00","傍晚":"18:00",
    "晚上":"20:00","深夜":"23:00",
}
HOUR_PATTERN = re.compile(r"(\d{1,2})\s*[点时:：](?:\s*(\d{1,2})\s*[分]?|半)?")
CN_HOUR_PATTERN = re.compile(
    r"([一二两三四五六七八九十]{1,3})\s*[点时]"
    r"\s*(半|[一二两三四五六七八九十]{1,3}\s*分?)?"
)
RELATIVE_DAY_RULES = (
    ("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1),
    ("今晚", 0), ("今夜", 0), ("今早", 0),
    ("明晚", 1), ("明早", 1),
    ("今天", 0), ("今日", 0),
)

def _resolve_festival(text: str) -> Optional[date]:
    if not FESTIVAL_AVAILABLE:
        return None
    for festival in _festival_lib:
        if festival.name in text:
            try:
                d = festival.at(year=datetime.now().year)
                if d < date.today():
                    d = festival.at(year=datetime.now().year + 1)
                return d
            except Exception:
                continue
    return None

def _extract_explicit_time(text: str) -> Optional[str]:
    from utils.text_utils import ChineseNumberParser

    m = HOUR_PATTERN.search(text)
    hour = minute = None
    if m:
        hour = int(m.group(1))
        minute = 30 if m.group(0).endswith("半") else (int(m.group(2)) if m.group(2) else 0)
    else:
        cn = None
        for match in CN_HOUR_PATTERN.finditer(text):
            before = text[max(0, match.start() - 4):match.start()]
            after = text[match.end():match.end() + 4]
            # 「好一点/舒服一点/一点也不」里的“一点”是程度，不是钟点。
            if re.search(r"[有好差]$", before) or after.startswith(("了", "也", "都", "不", "意思")):
                continue
            cn = match
            break
        if cn:
            hour = ChineseNumberParser.parse(cn.group(1))
            minute_text = (cn.group(2) or "").strip()
            if minute_text == "半":
                minute = 30
            else:
                minute = ChineseNumberParser.parse(minute_text.replace("分", "").strip()) if minute_text else 0
    if hour is None or minute is None:
        return None
    if hour < 12 and any(k in text for k in ["下午", "晚上", "傍晚", "今晚", "今夜", "明晚"]):
        hour += 12
    return f"{hour:02d}:{minute:02d}" if 0 <= hour <= 23 and 0 <= minute <= 59 else None

def _extract_keyword_time(text: str) -> Optional[str]:
    for kw, t in TIME_KEYWORDS.items():
        if kw in text:
            return t
    return None

def parse_time(text: str) -> Tuple[Optional[str], Optional[str], str]:
    parsed_date, parsed_time, parts = None, None, []
    dt = dateparser.parse(text, languages=["zh"],
                          settings={"PREFER_DATES_FROM":"future","RETURN_AS_TIMEZONE_AWARE":False})
    if dt:
        parsed_date = dt.strftime("%Y-%m-%d")
        has_time = HOUR_PATTERN.search(text) or any(k in text for k in TIME_KEYWORDS)
        if has_time and (dt.hour != 0 or dt.minute != 0):
            parsed_time = dt.strftime("%H:%M")
            parts.append("dateparser")
        parts.append("dateparser:date")
    if not parsed_date:
        fd = _resolve_festival(text)
        if fd:
            parsed_date = fd.strftime("%Y-%m-%d")
            parts.append("festival")
    if not parsed_date:
        for word, offset in RELATIVE_DAY_RULES:
            if word in text:
                parsed_date = (date.today() + timedelta(days=offset)).isoformat()
                parts.append("relative")
                break
    if not parsed_time:
        t = _extract_explicit_time(text) or _extract_keyword_time(text)
        if t:
            parsed_time = t
    if not parsed_date:
        return None, None, "failed"
    method = "dateparser" if parts == ["dateparser"] else \
             "festival"   if "festival" in parts else "composite"
    return parsed_date, parsed_time, method

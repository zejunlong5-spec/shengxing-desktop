"""
文本处理工具类 —— 中文数字解析 + 时间/日期人性化显示。

解决 voice_command.py 和 match_resolver.py 中 humanize_time/humanize_date 重复问题，
以及 intent.py 中 _cn_to_int 嵌入在 NLP 模块的问题。
"""

from datetime import datetime
from typing import Optional


# ── 中文数字映射 ──────────────────────────────────────────────────────────────
_CN_NUM = {
    "零": 0, "一": 1, "两": 2, "二": 2,
    "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10,
}


class ChineseNumberParser:
    """中文数字 → 整数（支持 1-99）。

    示例：
        ChineseNumberParser.parse("十五")  → 15
        ChineseNumberParser.parse("二十")  → 20
        ChineseNumberParser.parse("五")    → 5
        ChineseNumberParser.parse("99")    → 99
        ChineseNumberParser.parse("abc")   → None
    """

    @staticmethod
    def parse(token: str) -> Optional[int]:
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


class DateTimeHumanizer:
    """时间/日期 → 中文人性化显示。

    示例：
        DateTimeHumanizer.time("15:30")              → "下午3点30分"
        DateTimeHumanizer.time("09:00")              → "上午9点"
        DateTimeHumanizer.date("2026-05-31", today)  → "明天"
        DateTimeHumanizer.date("2026-06-15", today)  → "6月15日"
    """

    @staticmethod
    def time(time_str: Optional[str]) -> str:
        """'15:30' -> '下午3点30分'"""
        if not time_str:
            return ""
        try:
            h, m = map(int, time_str.split(":"))
        except ValueError:
            return time_str
        if h < 6:
            period, disp = "凌晨", h or 12
        elif h < 12:
            period, disp = "上午", h
        elif h == 12:
            period, disp = "中午", 12
        elif h < 18:
            period, disp = "下午", h - 12
        else:
            period, disp = "晚上", h - 12
        suffix = f"{m}分" if m else ""
        return f"{period}{disp}点{suffix}"

    @staticmethod
    def date(date_str: str, today: Optional[datetime] = None) -> str:
        """'2026-05-31' -> '明天'，超出相对范围则返回 '5月31日'"""
        today = (today or datetime.now()).date()
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            return date_str
        diff = (d - today).days
        label = {0: "今天", 1: "明天", 2: "后天", -1: "昨天"}.get(diff)
        return label or f"{d.month}月{d.day}日"

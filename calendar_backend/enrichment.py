"""
日历富化模块：农历、节气、节假日。

为指定月份每一天提供：
  - lunar:   农历月日（如"五月初六"）
  - term:    节气名称（如"芒种"），非节气日则为 None
  - holiday: 节假日名称，非节假日则为 None
  - weekend: 是否周末
"""

from datetime import date, timedelta
from typing import Optional, Dict

from borax.calendars.lunardate import LunarDate


# ─── 农历月/日中文 ────────────────────────────────────────────────
_CN_NUM = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十',
           '十一', '十二', '十三', '十四', '十五', '十六', '十七', '十八', '十九', '二十',
           '廿一', '廿二', '廿三', '廿四', '廿五', '廿六', '廿七', '廿八', '廿九', '三十']
_CN_MONTH = ['', '正月', '二月', '三月', '四月', '五月', '六月',
             '七月', '八月', '九月', '十月', '十一月', '十二月']


def _lunar_month_str(month: int, is_leap: bool) -> str:
    """农历月份中文，如 '正月'、'闰五月'"""
    name = _CN_MONTH[month]
    return f'闰{name}' if is_leap else name


def _lunar_day_str(day: int) -> str:
    """农历日期中文，如 '初一'、'十五'、'廿三'"""
    return _CN_NUM[day] if 1 <= day <= 30 else str(day)


# ─── 节假日映射（基于 solar_date） ──────────────────────────────────
# 公历固定节日
_SOLAR_HOLIDAYS = {
    (1, 1):   '元旦',
    (2, 14):  '情人节',
    (3, 8):   '妇女节',
    (3, 12):  '植树节',
    (4, 1):   '愚人节',
    (4, 5):   '清明节',   # 多数年份，个别 4 号由下方动态覆盖
    (5, 1):   '劳动节',
    (5, 4):   '青年节',
    (6, 1):   '儿童节',
    (7, 1):   '建党节',
    (8, 1):   '建军节',
    (9, 10):  '教师节',
    (10, 1):  '国庆节',
    (10, 31): '万圣夜',
    (12, 24): '平安夜',
    (12, 25): '圣诞节',
}

# 农历节日（固定在农历某月某日）
# 格式: (lunar_month, lunar_day) -> name
_LUNAR_HOLIDAYS = {
    (1, 1):   '春节',
    (1, 15):  '元宵节',
    (5, 5):   '端午节',
    (7, 7):   '七夕',
    (7, 15):  '中元节',
    (8, 15):  '中秋节',
    (9, 9):   '重阳节',
    (12, 29): '除夕',    # 腊月廿九或三十
    (12, 30): '除夕',
}

# 节气名称列表
_TERM_NAMES = [
    '小寒', '大寒', '立春', '雨水', '惊蛰', '春分',
    '清明', '谷雨', '立夏', '小满', '芒种', '夏至',
    '小暑', '大暑', '立秋', '处暑', '白露', '秋分',
    '寒露', '霜降', '立冬', '小雪', '大雪', '冬至',
]

# 需要彩色渲染的节日（重要性高）
_HIGHLIGHT_HOLIDAYS = {
    '春节', '元宵节', '清明节', '端午节', '中秋节', '重阳节',
    '除夕', '元旦', '劳动节', '国庆节',
    '小寒', '大寒', '立春', '雨水', '惊蛰', '春分',
    '清明', '谷雨', '立夏', '小满', '芒种', '夏至',
    '小暑', '大暑', '立秋', '处暑', '白露', '秋分',
    '寒露', '霜降', '立冬', '小雪', '大雪', '冬至',
}


def _get_holiday(d: date, lunar: LunarDate) -> Optional[str]:
    """综合判定节假日（先查农历、再查公历、最后看节气）"""
    # 农历节日
    lunar_key = (lunar.month, lunar.day)
    if lunar_key in _LUNAR_HOLIDAYS:
        # 除夕特殊处理：腊月廿九/三十都算除夕，如果本月只有29天，则(12,29) → 除夕
        h = _LUNAR_HOLIDAYS[lunar_key]
        if h == '除夕':
            # 确认这个月确实是腊月(12)
            if lunar.month != 12:
                return None
        return h

    # 公历节日
    solar_key = (d.month, d.day)
    if solar_key in _SOLAR_HOLIDAYS:
        return _SOLAR_HOLIDAYS[solar_key]

    # 清明动态日期（4 月 4 或 5 日，优先查节气）
    if lunar.term == '清明':
        return '清明节'

    # 其他节气
    if lunar.term:
        return lunar.term

    return None


def _is_highlight(holiday: Optional[str]) -> bool:
    """是否需要高亮渲染"""
    if not holiday:
        return False
    return holiday in _HIGHLIGHT_HOLIDAYS


# ─── 内存缓存（同一月内秒返回） ─────────────────────────────────────
_enrich_cache = {}   # {"2026-12": { date_str: {...}, ... }}


def get_month_enrichment(year: int, month: int) -> Dict[str, dict]:
    """
    获取指定月份每一天的富化数据（带内存缓存，同一月内微秒返回）。

    返回:
      {
        "2026-06-01": {
          "lunar": "五月十六",
          "term": null,
          "holiday": "儿童节",
          "highlight": true,
          "weekend": false
        },
        ...
      }
    """
    cache_key = f'{year}-{month}'
    if cache_key in _enrich_cache:
        return _enrich_cache[cache_key]

    result = {}
    # 计算该月天数
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    first_day = date(year, month, 1)
    days = (next_month - first_day).days

    for day_offset in range(days):
        d = first_day + timedelta(days=day_offset)
        date_str = d.strftime('%Y-%m-%d')

        # 农历
        try:
            lunar = LunarDate.from_solar_date(d.year, d.month, d.day)
            lunar_str = f'{_lunar_month_str(lunar.month, lunar.leap)}{_lunar_day_str(lunar.day)}'
        except Exception:
            lunar_str = ''
            lunar = None

        # 节气
        term = lunar.term if lunar else None

        # 节假日
        holiday = _get_holiday(d, lunar) if lunar else None

        # 高亮
        highlight = _is_highlight(holiday) or _is_highlight(term)

        # 周末
        weekend = d.weekday() >= 5  # 5=Sat, 6=Sun

        result[date_str] = {
            'lunar': lunar_str,
            'term': term,
            'holiday': holiday,
            'highlight': highlight,
            'weekend': weekend,
        }

    _enrich_cache[cache_key] = result
    return result

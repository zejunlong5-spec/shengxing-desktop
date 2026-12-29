"""工作日 / 法定节假日 / 调休判定 — chinese-calendar 开源库。

数据源：chinese-calendar（GitHub: LKI/chinese-calendar），内置国务院历年
官方节假日安排（含调休补班），随官方发布更新。对老人/视障用户的实际意义：
出门办事、去医院、去政务大厅、通勤前，先问一句「那天上不上班」，避免白跑。

边界（实事求是）：
- 这是官方年度安排数据，不是实时接口；每年国务院发通知后由库更新。
- 未收录年份（太远的未来）如实说查不了，不猜。
- 纯函数 describe_day 可脱离网络单测。
"""
from __future__ import annotations

from datetime import date as _date
from typing import Any, Dict

# chinese-calendar 的节日名是英文，翻成中文播报
_HOLIDAY_ZH = {
    "New Year's Day": "元旦",
    "New Year's Eve": "除夕",
    "Spring Festival": "春节",
    "Tomb-sweeping Day": "清明节",
    "Labour Day": "劳动节",
    "Dragon Boat Festival": "端午节",
    "Mid-autumn Festival": "中秋节",
    "National Day": "国庆节",
    "Anti-Fascist War Victory Day": "抗战胜利纪念日",
}

_WEEKDAY_ZH = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def describe_day(d: _date) -> Dict[str, Any]:
    """某一天 → 工作日/假日/调休 的完整判定 + 一句人话。绝不抛错。"""
    base: Dict[str, Any] = {
        "date": d.isoformat(),
        "weekday": _WEEKDAY_ZH[d.weekday()],
    }
    try:
        import chinese_calendar as cc
    except ImportError:
        return {**base, "available": False,
                "text": "节假日数据组件没装好，暂时查不了工作日"}

    try:
        on_holiday, name = cc.get_holiday_detail(d)
        workday = cc.is_workday(d)
        in_lieu = cc.is_in_lieu(d)
    except NotImplementedError:
        return {**base, "available": False,
                "text": f"{d.year} 年的节假日安排还没收录，这一天暂时查不了"}
    except Exception:
        return {**base, "available": False, "text": "节假日数据读取失败，过一会儿再试"}

    zh = _HOLIDAY_ZH.get(name, name) if name else ""
    ds = f"{d.year}年{d.month}月{d.day}日"
    wk = base["weekday"]

    if workday:
        if name and d.weekday() >= 5:
            text = f"{ds}是{wk}，但要上班——{zh}调休补班，别记成休息"
        else:
            text = f"{ds}是{wk}，正常工作日，要上班"
    else:
        if name and on_holiday:
            if in_lieu:
                text = f"{ds}是{wk}，{zh}调休放假，不用上班"
            else:
                text = f"{ds}是{wk}，{zh}假期，不用上班"
        else:
            text = f"{ds}是{wk}，普通周末，休息"

    return {
        **base,
        "available": True,
        "is_workday": bool(workday),
        "is_holiday": bool(on_holiday),
        "in_lieu": bool(in_lieu),
        "holiday": zh,
        "text": text,
    }
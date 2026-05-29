"""
播报文案构建 —— 合并三处散落的文案生成逻辑。

来源：
  - build_speech()       来自 match_resolver.py
  - query_speech()       来自 voice_command.py:_query_speech
  - describe_conflicts() 来自 conflict.py

注意：这些是纯模板拼接函数，不需要类封装。
"""

from datetime import datetime
from typing import Optional, Dict, Any, List

from utils.text_utils import DateTimeHumanizer


def build_speech(result: Dict[str, Any], intent: str) -> str:
    """
    根据 resolve_matches() 返回的结构生成播报/toast 文案。
    """
    action = result.get("action", "")
    sf = result.get("speech_fields", {})

    # delete 系列
    if action == "not_found":
        day = sf.get("day_label", "")
        kw  = sf.get("kw_display", "相关")
        return f"{day}没有找到{kw}的安排" if day else f"没有找到{kw}的安排"

    if action == "confirm_delete":
        return (
            f"要删除{sf.get('day_label','')}"
            f"{sf.get('time_label','')}的"
            f"{sf.get('title','')}吗？"
        )

    if action == "batch_confirm_delete":
        day = sf.get("day_label", "")
        cnt = sf.get("count", 0)
        return f"{day}共有{cnt}个安排，请逐个确认是否删除" if day else f"共有{cnt}个安排，请逐个确认是否删除"

    if action == "disambiguate_delete":
        cnt = sf.get("count", 0)
        return f"找到 {cnt} 个匹配，请选择要删除哪一个"

    # update 系列
    if action == "confirm_update":
        return (
            f"要把{sf.get('title','')}从"
            f"{sf.get('day_label','')}"
            f"{sf.get('time_label','')}"
            f"改到"
            f"{sf.get('new_day_label','')}"
            f"{sf.get('new_time_label','')}吗？"
        )

    if action == "batch_confirm_update":
        day = sf.get("day_label", "")
        cnt = sf.get("count", 0)
        return f"{day}共有{cnt}个安排，请逐个确认修改" if day else f"共有{cnt}个安排，请逐个确认修改"

    if action == "disambiguate_update":
        cnt = sf.get("count", 0)
        return f"找到 {cnt} 个匹配，请选择要修改哪一个"

    return ""


def query_speech(date_str: str, events: List[Dict[str, Any]],
                  today: Optional[datetime] = None) -> str:
    """生成查询结果的播报文案。"""
    day = DateTimeHumanizer.date(date_str, today)
    if not events:
        return f"{day}没有安排"
    head  = f"{day}有 {len(events)} 个事件："
    items = "，".join(
        f"{DateTimeHumanizer.time(e['event_time'])} {e['title']}" for e in events
    )
    return head + items


def describe_conflicts(conflicts: List[Dict[str, Any]]) -> str:
    """生成一句可展示/可播报的冲突说明。"""
    if not conflicts:
        return ""
    parts = [f"{c['event_time']} {c['title']}" for c in conflicts]
    return "该时段已有安排：" + "，".join(parts)

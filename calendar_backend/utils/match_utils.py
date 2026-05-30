"""
模糊匹配算法类 —— 标题 + 时间联合模糊匹配。

从 intent.py 提取 _title_score 和 match_events，封装为独立工具类。
这是项目核心算法之一：用于语音指令中定位用户要操作的事件。
"""

import difflib
from typing import Optional, List, Dict, Any, Tuple

from utils.time_utils import TimeCalculator


class FuzzyEventMatcher:
    """标题 + 时间联合模糊匹配器（纯函数，无状态）。

    评分公式：
        combined = 0.6 × title_score + 0.4 × time_proximity
        - 标题为主（60%），时间为辅（40%）
        - query_time 为 None 时退化为纯标题匹配

    示例（模糊场景）：
        存储事件: "部门开会" @ 09:00
        语音识别: "开会" @ 09:00
        title_score=1.0, time_score=1.0 → combined=1.0 → 命中
    """

    @staticmethod
    def title_similarity(query: str, title: str) -> float:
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

    @staticmethod
    def match(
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

        返回：
            - title 为空 → 按时间邻近排序（有 query_time）或全返回
            - 否则 → 相似度 >= threshold 的事件，按分数从高到低排列
        """
        if not title:
            # 无标题时：有 query_time 则按时间邻近排序，否则全部返回
            if query_time:
                scored = [
                    (ev, TimeCalculator.proximity_score(ev.get("event_time"), query_time))
                    for ev in events
                ]
                scored.sort(key=lambda p: p[1], reverse=True)
                return scored
            return [(e, 0.0) for e in events]

        # 标题 + 时间联合评分
        scored = []
        for ev in events:
            ts = FuzzyEventMatcher.title_similarity(title, ev.get("title", ""))
            tps = TimeCalculator.proximity_score(ev.get("event_time"), query_time)
            combined = 0.6 * ts + 0.4 * tps
            scored.append((ev, combined))
        filtered = [(ev, s) for ev, s in scored if s >= threshold]
        filtered.sort(key=lambda p: p[1], reverse=True)
        return filtered

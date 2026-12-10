"""
每日简报（Day4）。

LLM 主路径复用 nlp_parser 的千问范式（DashScope OpenAI 兼容、qwen-plus、去 fence 解析），
但做两点稳健化：
  1. 客户端【惰性构造】：os.environ.get（而非 nlp_parser 的硬取），没配 key 不崩，直接走模板；
  2. 任何异常（无 openai 包 / 超时 / JSON 解析失败）都降级为规则模板（method="fallback"）。
"""

import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime
from typing import List, Dict, Any, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("briefing")

_SYS = """你是日程简报助手。基于给定的按天分组事件，为每一天写一段 2-4 句的中文简报：
概述当天安排、点出时间紧凑或冲突、给一句可执行的小建议。语气简洁友好，不要编造不存在的事件。
严格输出 JSON 数组（不要 markdown、不要注释）：
[{"date":"YYYY-MM-DD","summary":"...","tips":["..."]}]"""


# LLM 调用统一走 agent.llm.chat_sync（不传 provider → 跟随运行时/UI 切换的供应商）。
# 无可用 key 时 get_provider 抛错，由 generate_briefing 的 try/except 降级为模板。

# ── 简报结果缓存 ──────────────────────────────────────────────────────────
# 每次打开日程面板都会重算；事件没变时直接复用，省掉 6~8s 的 LLM 等待。
# key 含日期范围 + 事件内容指纹，事件一变化 key 即变，不会显示陈旧简报。
_BRIEF_CACHE: "OrderedDict[str, tuple]" = OrderedDict()
_BRIEF_CACHE_LOCK = threading.Lock()
_BRIEF_CACHE_TTL = 30 * 60   # 30 分钟
_BRIEF_CACHE_MAX = 32        # 最多 32 个范围/版本，超出淘汰最旧


def _brief_cache_key(by_day: List[Dict[str, Any]], today: str = "") -> str:
    payload = json.dumps({"today": today, "days": by_day},
                         ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _brief_cache_get(key: str):
    with _BRIEF_CACHE_LOCK:
        ent = _BRIEF_CACHE.get(key)
        if not ent:
            return None
        ts, value, ttl = ent
        if time.time() - ts > ttl:
            _BRIEF_CACHE.pop(key, None)
            return None
        _BRIEF_CACHE.move_to_end(key)
        return value


def _brief_cache_set(key: str, value, ttl: float = _BRIEF_CACHE_TTL) -> None:
    with _BRIEF_CACHE_LOCK:
        _BRIEF_CACHE[key] = (time.time(), value, ttl)
        _BRIEF_CACHE.move_to_end(key)
        while len(_BRIEF_CACHE) > _BRIEF_CACHE_MAX:
            _BRIEF_CACHE.popitem(last=False)


def _has_tight(items: List[Dict[str, Any]], minutes: int = 30) -> bool:
    s = sorted(items, key=lambda x: x["time"])
    for a, b in zip(s, s[1:]):
        try:
            ga = datetime.strptime(a["time"], "%H:%M")
            gb = datetime.strptime(b["time"], "%H:%M")
        except ValueError:
            continue
        if 0 <= (gb - ga).total_seconds() / 60 < minutes:
            return True
    return False


def _fallback(by_day: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for d in by_day:
        items = d.get("items", [])
        if not items:
            out.append({"date": d["date"], "weekday": d.get("weekday", ""),
                        "summary": "当天没有安排，可以好好休息或处理积压事项。", "tips": []})
            continue
        head = "、".join(f'{i["time"]}{i["title"]}' for i in items[:3])
        more = f" 等 {len(items)} 项" if len(items) > 3 else ""
        out.append({
            "date": d["date"], "weekday": d.get("weekday", ""),
            "summary": f"共 {len(items)} 个安排：{head}{more}。",
            "tips": (["相邻日程时间较近，记得预留路程时间。"] if _has_tight(items) else []),
        })
    return out


def _parse_json_array(raw: str) -> list:
    """容忍模型在 JSON 数组前后输出多余文字（如智谱会在数组后追加说明）。
    先直解，失败则用正则提取首个 [...] 再解；仍失败则抛出让外层降级模板。"""
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\[.*\]", raw, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def generate_briefing(by_day: List[Dict[str, Any]],
                      today: Optional[str] = None) -> Dict[str, Any]:
    """
    by_day: [{date, weekday, items:[{time,title,category}]}]（含空天）
    return: { briefs:[{date, weekday, summary, tips:[...]}], method:"llm"|"fallback" }
    """
    today = today or datetime.now().strftime("%Y-%m-%d")

    # 整个区间零事件：直接用确定性空天模板，不调 LLM。
    # 否则模型可能把「没有安排」的空天幻觉成「有去北京开会的安排」。
    if not any(d.get("items") for d in by_day):
        logger.info("简报：所选区间无任何事件，使用空安排模板（跳过 LLM）")
        return {"briefs": _fallback(by_day), "method": "empty"}

    # 事件内容 + 日期范围不变则复用上次结果（每次打开面板都会重算）
    cache_key = _brief_cache_key(by_day, today)
    cached = _brief_cache_get(cache_key)
    if cached is not None:
        logger.info("简报命中缓存，跳过 LLM")
        return cached

    try:
        from agent.llm import chat_sync
        resp = chat_sync(
            [{"role": "user",
              "content": json.dumps({"today": today, "days": by_day}, ensure_ascii=False)}],
            system=_SYS,
            max_tokens=900,
            # 简报是「可降级」的辅助内容：短超时 + 不重试，避免拖住整个面板；
            # 失败立即降级规则模板（agent 主链路仍用默认 60s/2 次重试）。
            timeout=12.0,
            max_retries=0,
        )
        raw = resp.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        arr = _parse_json_array(raw.strip())

        # 用 by_day 的 weekday 回填，确保前端能显示星期
        wmap = {d["date"]: d.get("weekday", "") for d in by_day}
        empty_dates = {d["date"] for d in by_day if not d.get("items")}
        fb_by_date = {b["date"]: b for b in _fallback(by_day)}

        # 只保留真实请求范围内、且不重复的日期；空天一律用确定性文案覆盖，
        # 防止模型给「没有事件的那天」编造会议/出行；漏掉的日期用模板补齐。
        clean: List[Dict[str, Any]] = []
        seen = set()
        for b in arr:
            ds = b.get("date")
            if ds not in wmap or ds in seen:
                continue
            seen.add(ds)
            if ds in empty_dates:
                clean.append(dict(fb_by_date[ds]))
                continue
            b.setdefault("tips", [])
            b["weekday"] = wmap[ds]
            clean.append(b)
        for d in by_day:
            if d["date"] not in seen:
                clean.append(dict(fb_by_date[d["date"]]))
        clean.sort(key=lambda x: x.get("date", ""))

        logger.info(f"简报 LLM 生成 {len(clean)} 天（空天已强制为无安排）")
        result = {"briefs": clean, "method": "llm"}
        _brief_cache_set(cache_key, result)
        return result
    except Exception as e:
        logger.warning(f"简报 LLM 失败，降级模板: {e}")
        result = {"briefs": _fallback(by_day), "method": "fallback"}
        # 降级结果只缓存 60s：避免 LLM 短暂故障恢复后，仍长时间显示规则模板
        _brief_cache_set(cache_key, result, ttl=60)
        return result

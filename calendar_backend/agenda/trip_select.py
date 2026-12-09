"""
去程智能筛选（Day5）。

确定性算法：硬筛（时段+有票，一票否决）→ 软排（天气为主 > 行程）→ top3。
极端天气走独立分支（range 模式自然让路，day 模式仅提醒）。
不联网、不调 LLM、不产出车次（车次只来自传入的路线数据）。
"""
import concurrent.futures
import json
import os
import time
from typing import List, Dict, Any, Optional

from agenda.weather import weather_score, is_extreme

# 软排权重：天气 ≫ 行程（你定的"天气 > 时间"）
W_WEATHER = 10.0
W_TRIP = 1.0

_SOLD = {"无", "--", "候补", "*", ""}

MAX_RANGE_DAYS = 4          # 区间硬上限（前端也要拦）
TOTAL_BUDGET_SEC = 20       # 多天查询总时间预算


def _has_ticket(train: Dict[str, Any]) -> bool:
    return any(v not in _SOLD for v in (train.get("seats") or {}).values())


def _in_period(depart: str, period: str) -> bool:
    """时段匹配。depart 'HH:MM'；period: am(<12:00) / pm(≥12:00) / any。"""
    if period == "any" or not depart:
        return True
    try:
        hour = int(depart.split(":")[0])
    except (ValueError, IndexError):
        return True
    return hour < 12 if period == "am" else hour >= 12


def _ticket_tier(train: Dict[str, Any]) -> int:
    """有票席别数（行程分的一部分）。"""
    return sum(1 for v in (train.get("seats") or {}).values() if v not in _SOLD)


def _trip_score(train: Dict[str, Any], route_type: str) -> float:
    """行程分：有票档 + 直达加分 + 历时短加分（次于天气）。"""
    s = _ticket_tier(train) * 2
    if route_type == "direct":
        s += 5
    dur = train.get("duration", "")
    try:                                   # "HH:MM" 历时，越短越高（封顶）
        h, m = map(int, dur.split(":"))
        s += max(0, 8 - (h * 60 + m) / 60)
    except (ValueError, AttributeError):
        pass
    return s


def select_outbound(
    candidates_by_day: Dict[str, List[Dict[str, Any]]],
    weather_by_day: Dict[str, Optional[Dict[str, Any]]],
    *,
    mode: str = "day",          # "day" | "range"
    period: str = "any",        # "am" | "pm" | "any"
    top_n: int = 3,
) -> Dict[str, Any]:
    """
    candidates_by_day: {date: [train,...]}  train 含 train_no/depart/arrive/duration/seats/route_type
    weather_by_day:    {date: 出发地weather|None}   # Day5：出发地天气，非目的地
    返回 { trains:[...top_n 已排序，含 score/weather_score/extreme...], extreme_days:[...], mode, period }
    """
    scored: List[Dict[str, Any]] = []
    extreme_days: List[Dict[str, Any]] = []

    for date, trains in candidates_by_day.items():
        w = weather_by_day.get(date)
        w_score = weather_score(w)
        extreme = is_extreme(w)
        if extreme:
            extreme_days.append({"date": date, "advice": f"{date} 天气恶劣（{(w or {}).get('condition','')}），建议避开"})

        for tr in trains:
            # —— 硬筛：时段 + 有票（天气无权干涉）——
            if not _in_period(tr.get("depart", ""), period):
                continue
            if not _has_ticket(tr):
                continue

            # —— 软排：天气为主 > 行程 ——
            comp = w_score * W_WEATHER + _trip_score(tr, tr.get("route_type", "direct")) * W_TRIP
            scored.append({
                **tr,
                "date": date,
                "weather_score": w_score,
                "extreme": extreme,
                "score": round(comp, 1),
            })

    # day 模式只有一天 → weather_score 对所有车相同 → 实际按行程分排序（符合"当天选趟车"）
    # range 模式 → 天气好的那天整体靠前（选天让路）
    scored.sort(key=lambda x: x["score"], reverse=True)

    return {
        "mode": mode,
        "period": period,
        "trains": scored[:top_n],
        "extreme_days": extreme_days,
        "method": "ranked",
    }


# ── 并发多天查询 ───────────────────────────────────────────────────

def gather_candidates(home_city: str, dest_city: str, dates: List[str],
                      source) -> tuple:
    """
    并发查多天候选（每天一个 enumerate_routes），受总预算约束；
    超预算的天 → 跳过并标记（降级），保证最坏情况有上限。
    返回 (candidates_by_day, skipped_dates)。
    """
    from agenda.travel import enumerate_routes

    dates = dates[:MAX_RANGE_DAYS]               # 硬截断
    out, skipped = {}, []
    deadline = time.time() + TOTAL_BUDGET_SEC

    def one(d):
        routes = enumerate_routes(home_city, dest_city, d, source)
        # 把每条路线的车次摊平成"当天候选车次"，带上 route_type
        trains = []
        for r in routes:
            for leg in r.get("legs", []):
                for t in leg.get("trains", []):
                    trains.append({**t, "route_type": r["type"], "transfers": r.get("transfers", [])})
        return d, trains

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(MAX_RANGE_DAYS, len(dates))) as ex:
        futures = {ex.submit(one, d): d for d in dates}
        for fut in concurrent.futures.as_completed(futures):
            if time.time() > deadline:            # 超总预算 → 剩余天放弃
                skipped.append(futures[fut])
                continue
            try:
                d, trains = fut.result(timeout=max(1, int(deadline - time.time())))
                out[d] = trains
            except Exception:
                skipped.append(futures[fut])      # 该天失败 → 降级跳过
    return out, skipped


# ── LLM 收尾（只解释，不决策）─────────────────────────────────────

def explain_selection(selected_train: Optional[Dict[str, Any]],
                      weather: Optional[Dict[str, Any]],
                      event: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    把【已确定的】车次 + 天气 + 关联事件，翻成一段人话 + 软建议。
    不改车次、不选车次（决策已由 select_outbound 完成）。
    """
    fallback = _explain_fallback(selected_train, weather, event)
    key = os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return {"text": fallback, "method": "fallback"}
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key,
                        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
        sys = ("你是出行助手。基于【已选定】的车次、当天天气、关联日程，"
               "写 2-3 句中文说明为什么这趟合适，并给一条软建议（带伞/早点出门等）。"
               "不要建议换车次，不要编造余票或车次。")
        payload = {"train": selected_train, "weather": weather, "event": event}
        resp = client.chat.completions.create(
            model="qwen-plus", max_tokens=200,
            messages=[{"role": "system", "content": sys},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
        return {"text": resp.choices[0].message.content.strip(), "method": "llm"}
    except Exception:
        return {"text": fallback, "method": "fallback"}


def _explain_fallback(tr: Optional[Dict[str, Any]],
                      w: Optional[Dict[str, Any]],
                      event: Optional[Dict[str, Any]]) -> str:
    if not tr:
        return "暂无推荐车次，请在 12306 手动查询。"
    parts = [f'建议乘坐 {tr.get("train_no","")}（{tr.get("depart","")}→{tr.get("arrive","")}）']
    if tr.get("route_type") == "transfer" and tr.get("transfers"):
        parts.append(f'经 {"、".join(tr["transfers"])} 中转')
    if w and w.get("condition"):
        parts.append(f'当天{w["city"]}{w["condition"]}')
        pp = w.get("precip_prob")
        if isinstance(pp, (int, float)) and pp >= 50:
            parts.append("记得带伞")
    return "，".join(parts) + "。"


# ── Day5 §12 手动日期建议：按用户选的日期生成分析意见 ────────────

def explain_for_date(date: str, weather: Optional[Dict[str, Any]],
                     trains: List[Dict[str, Any]], trip: Dict[str, Any]) -> Dict[str, Any]:
    """
    为手动选择的日期生成分析意见。LLM 有 key 时调，无 key 降级模板。
    系统 prompt 限定：基于该日天气+车次给建议，不要建议换日期（因为用户已手动选了这天）。
    """
    fallback = _explain_for_date_fallback(date, weather, trains, trip)
    key = os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return {"text": fallback, "method": "fallback"}
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key,
                        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
        sys = (
            "你是出行助手。用户已手动选定出发日期，请基于该日期的【出发地天气】和【可选车次列表】，"
            "写2-3句中文出行建议。内容：天气注意事项（带伞/保暖/防暑）+ 车次推荐（哪趟时间好/票多）。"
            "不要建议换日期（用户已选定这天），不要编造车次或余票。"
        )
        payload = {
            "date": date, "weather": weather,
            "trains": [{"train_no": t.get("train_no"), "depart": t.get("depart") or t.get("depart_time"),
                        "arrive": t.get("arrive") or t.get("arrive_time"),
                        "seats": t.get("seats", {})} for t in trains[:5]],
            "route": f'{trip.get("from_city","")}→{trip.get("to_city","")}',
        }
        resp = client.chat.completions.create(
            model="qwen-plus", max_tokens=200,
            messages=[{"role": "system", "content": sys},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
        return {"text": resp.choices[0].message.content.strip(), "method": "llm"}
    except Exception:
        return {"text": fallback, "method": "fallback"}


def _explain_for_date_fallback(date: str, weather: Optional[Dict[str, Any]],
                                trains: List[Dict[str, Any]],
                                trip: Dict[str, Any]) -> str:
    """模板兜底：日期 + 天气 + 车次概况 → 一段人话"""
    route = f'{trip.get("from_city","")}→{trip.get("to_city","")}'
    parts = [f'{date} {route}']

    if weather and weather.get("condition"):
        parts.append(f'天气{weather["condition"]}')
        pp = weather.get("precip_prob")
        if isinstance(pp, (int, float)) and pp >= 50:
            parts.append(f'降水概率{int(pp)}%，记得带伞')
        low = weather.get("low")
        if isinstance(low, (int, float)) and low <= 5:
            parts.append("气温低，注意保暖")
        high = weather.get("high")
        if isinstance(high, (int, float)) and high >= 32:
            parts.append("高温，注意防暑")

    n = len(trains)
    if n == 0:
        parts.append("当天暂无可选车次，请换一天或放宽时段")
    else:
        parts.append(f'当天有{n}趟可选')
        # 找票最多的那趟
        best = max(trains, key=lambda t: sum(1 for v in (t.get("seats") or {}).values()
                                              if v not in ("无", "--", "候补", "", "售罄")), default=None)
        if best and best.get("train_no"):
            parts.append(f'推荐{best["train_no"]}（{best.get("depart","")}→{best.get("arrive","")}）')

    return "，".join(parts) + "。"

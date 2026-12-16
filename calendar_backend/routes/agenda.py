# routes/agenda.py —— 与 routes/events.py / routes/voice.py / routes/sse.py 同级

from datetime import datetime, timedelta
from typing import Dict, Any
from fastapi import APIRouter
from loguru import logger

from schemas import AgendaRequest, TrainQueryRequest, PlanTripRequest, SelectTrainRequest
from response import ok
from agenda import build_agenda_report      # 子包对外唯一入口（agenda/__init__.py 暴露）
from agenda.train_query import query_trains
from agenda.travel import (
    station_to_city, _station_of, resolve_station, enumerate_routes, leftticket_url,
)

router = APIRouter(prefix="/api/agenda", tags=["行程分析"])


@router.post("/analyze")
def analyze(body: AgendaRequest):
    """
    一键 AI 日程分析。返回 data = AgendaReport：
      data_analysis   确定性统计
      daily_briefing  每日简报（method=llm/fallback）
      booking_plan    12306 订票计划（只规划不代订）

    sections 可选传子集只算其中几段（如只要简报）。
    """
    report = build_agenda_report(
        start_date=body.start_date,
        end_date=body.end_date,
        home_city=body.home_city,
        sections=body.sections,
        events=body.events,
    )
    return ok(report)


# ── Day4 增强：火车票实时查询 ─────────────────────────────────────

@router.post("/query-trains")
def query_trains_endpoint(body: TrainQueryRequest):
    """
    查询火车票：按天返回 top 3 空闲车次，按空闲数量排序。

    空闲条件：
      1. 有余票（非"无"/"候补"）
      2. 不与当天日历事件冲突

    有 RAIL_COOKIE 环境变量 → 实时查询 12306（method=live）
    无 Cookie → 降级占位数据（method=fallback），功能不崩
    """
    result = query_trains(
        from_station=body.from_station,
        to_station=body.to_station,
        start_date=body.start_date,
        end_date=body.end_date,
    )
    return ok(result)


# ════════════════════════════════════════════════════════════════════
# ── Day5 §12：行程规划 + 车次选定（贯通链路）──────────────────────
# ════════════════════════════════════════════════════════════════════

@router.post("/plan-trip")
def plan_trip(body: PlanTripRequest):
    """
    造 trip + 查候选车次 + 出发地天气 + 智能筛选 top3。

    两模式：
      - manual: 传 from_station / to_station（前端车次查询区手动填的站名）
      - auto:   传 from_city / to_city（日历探测的城市名）

    返回 trip 对象 + ranked top3 车次 + 天气 + 极端天气提醒。
    这是 Day5 §12.4 链路中 ①→②→③→④ 步的统一入口。
    """
    dates  = body.dates[:4]                               # ≤4 天硬截断
    period = body.period

    # ── 解析起止站/城 ──
    from_code = to_code = ""
    if body.mode == "manual":
        from_station = body.from_station or ""
        to_station   = body.to_station or ""
        # 具体车站必须保留自身代码；城市仅用于天气/行程归类。
        from_station, from_city, from_code = resolve_station(from_station)
        to_station, to_city, to_code = resolve_station(to_station)
        from_city = from_city or station_to_city(from_station) or from_station
        to_city = to_city or station_to_city(to_station) or to_station
    else:
        from_city = body.from_city or ""
        to_city   = body.to_city   or ""
        from_station, from_city, from_code = resolve_station(from_city) if from_city else ("", "", "")
        to_station, to_city, to_code = resolve_station(to_city) if to_city else ("", "", "")

    if not dates:
        dates = [datetime.now().strftime("%Y-%m-%d")]

    # ── ② 查候选车次（并发，真实数据）──
    try:
        train_result = query_trains(
            from_station=from_code or from_station or from_city,
            to_station=to_code or to_station or to_city,
            start_date=dates[0],
            end_date=dates[-1] if len(dates) > 1 else dates[0],
        )
        candidates: list = []
        for day in train_result.get("days", []):
            for t in day.get("trains", []):
                candidates.append({
                    "train_no":    t.get("train_no", ""),
                    "depart":      t.get("depart_time", ""),
                    "arrive":      t.get("arrive_time", ""),
                    "duration":    t.get("duration", ""),
                    "seats":       t.get("seats", {}),
                    "available":   t.get("available", True),
                    "has_conflict": t.get("has_conflict", False),
                    "deeplink":    t.get("deeplink", ""),
                    "date":        day.get("date", dates[0]),
                })
        query_method = train_result.get("method", "fallback")
    except Exception as e:
        logger.warning(f"plan-trip 查车次失败: {e}")
        candidates = []
        query_method = "fallback"

    # ── ③ 出发地天气 ──
    weather_by_day: Dict[str, Any] = {}
    try:
        from agenda.weather import collect_weather
        weather_dates = [(from_city, d) for d in dates]
        weather_result = collect_weather(weather_dates)
        for d in dates:
            weather_by_day[d] = weather_result.get("by_city", {}).get(from_city)
    except Exception as e:
        logger.warning(f"plan-trip 天气查询失败: {e}")

    # ── ④ 智能筛选 top3 ──
    ranked: list = []
    extreme_days: list = []
    try:
        from agenda.trip_select import select_outbound
        # 按天分组 candidates
        cand_by_day: Dict[str, list] = {}
        for c in candidates:
            d = c.get("date", dates[0])
            cand_by_day.setdefault(d, []).append(c)
        sel_result = select_outbound(
            cand_by_day, weather_by_day,
            mode=("range" if len(dates) > 1 else "day"),
            period=period,
        )
        ranked = sel_result.get("trains", [])
        extreme_days = sel_result.get("extreme_days", [])
    except Exception as e:
        logger.warning(f"plan-trip 筛选失败: {e}")
        ranked = candidates[:3]   # 降级：直接取前3

    # ── 组装 trip ──
    trip = {
        "source":          body.mode,
        "from_city":       from_city,
        "to_city":         to_city,
        "from_station":    from_station,
        "from_code":       from_code,
        "to_station":      to_station,
        "to_code":         to_code,
        "date_range":      [dates[0], dates[-1]] if dates else [],
        "period":          period,
        "anchor_event_id": body.anchor_event_id,
        "candidates":      candidates,
        "routes":          [],
        "selected_train":  None,
        "weather_by_day":  weather_by_day,
        "explanation":     None,
    }

    return ok({
        "trip":          trip,
        "ranked":        ranked,
        "extreme_days":  extreme_days,
        "query_method":  query_method,
    })


@router.post("/select-train")
def select_train(body: SelectTrainRequest):
    """
    用户点「选定」后调用：生成路线 + (绑事件则)落库 + LLM 解释。

    Day5 §12.4 链路中的 ⑤ 步。
    """
    trip  = body.trip
    train = body.train

    # ── ⑤ 生成路线（直达 + 中转）──
    routes: list = []
    try:
        date = train.get("depart_date") or train.get("date") or (
            trip.get("date_range", [None])[0] if trip.get("date_range") else None
        )
        if date:
            routes = enumerate_routes(
                trip.get("from_city", ""),
                trip.get("to_city", ""),
                date,
                from_station=trip.get("from_code") or trip.get("from_station", ""),
                to_station=trip.get("to_code") or trip.get("to_station", ""),
            )
    except Exception as e:
        logger.warning(f"select-train 路线生成失败: {e}")

    # ── 绑定了事件才落库（§十）──
    eid = body.anchor_event_id or trip.get("anchor_event_id")
    if eid:
        try:
            from crud import update_event
            train_date = train.get("depart_date") or train.get("date") or ""
            update_event(eid,
                         description=f"🚆 {train.get('train_no','')} "
                                     f"{train.get('depart','')}→{train.get('arrive','')} "
                                     f"({train_date})")
        except Exception as e:
            logger.warning(f"select-train 写库失败: {e}")

    # ── 人话解释（LLM 只解释，不决策）──
    explanation = ""
    try:
        w = (trip.get("weather_by_day") or {}).get(
            train.get("depart_date") or train.get("date") or
            (trip.get("date_range", [None])[0] if trip.get("date_range") else None)
        )
        from agenda.trip_select import explain_selection
        expl_result = explain_selection(train, w, {
            "to_city": trip.get("to_city", ""),
            "title": f"{trip.get('from_city','')}→{trip.get('to_city','')}",
        })
        explanation = expl_result.get("text", "")
    except Exception as e:
        logger.warning(f"select-train 解释生成失败: {e}")

    return ok({
        "routes":       routes,
        "explanation":  explanation,
        "selected_train": train,
    })

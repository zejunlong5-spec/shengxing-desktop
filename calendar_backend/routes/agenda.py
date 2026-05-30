# routes/agenda.py —— 与 routes/events.py / routes/voice.py / routes/sse.py 同级

from fastapi import APIRouter
from schemas import AgendaRequest, TrainQueryRequest
from response import ok
from agenda import build_agenda_report      # 子包对外唯一入口（agenda/__init__.py 暴露）
from agenda.train_query import query_trains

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

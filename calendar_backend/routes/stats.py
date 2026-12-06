# routes/stats.py —— 参赛成果量化统计接口

from fastapi import APIRouter

from response import ok
from metrics import get_overview_stats

router = APIRouter(prefix="/api/stats", tags=["成果统计"])


@router.get("/overview")
def stats_overview():
    """返回作品介绍页所需的实时统计（日程、语音、系统规模）。"""
    return ok(get_overview_stats())

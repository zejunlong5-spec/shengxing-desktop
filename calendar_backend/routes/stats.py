# routes/stats.py —— 参赛成果量化统计接口

from fastapi import APIRouter

from response import ok
from metrics import get_overview_stats
from agent.local_router import get_stats_snapshot, reset_stats, health_status

router = APIRouter(prefix="/api/stats", tags=["成果统计"])


@router.get("/overview")
def stats_overview():
    """返回作品介绍页所需的实时统计（日程、语音、系统规模）。"""
    return ok(get_overview_stats())


@router.get("/local-router")
def local_router_stats(reset: int = 0):
    """本地学生路由埋点快照（进程内，重启清零）。

    启用后看真实流量：attempted / hit / fallback(按原因) / 命中工具分布 / 平均延迟。
    传 ?reset=1 清零计数窗口。默认关闭时 attempted 恒为 0。
    """
    if reset:
        reset_stats()
    return ok(get_stats_snapshot())


@router.get("/local-router/health")
def local_router_health(refresh: int = 0):
    """本地路由健康状态（5 秒短缓存）。

    返回 enabled / healthy / url / model / 最近错误类别 / 探测错误类别。
    传 ?refresh=1 强制刷新缓存（重新探测 8001）。
    """
    if refresh:
        from agent.local_router import _reset_health_cache
        _reset_health_cache()
    return ok(health_status())

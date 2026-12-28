"""时事热点接口：真实联网搜索与来源约束摘要。"""

from fastapi import APIRouter

from news_service import NewsError, get_hotspots
from response import fail, ok

router = APIRouter(prefix="/api/news", tags=["新闻热点"])


@router.get("/hotspots")
def hotspots():
    # 优先用 Agent 侧预热好的缓存：前端定时播报/面板与语音「念新闻」共用同一份数据，
    # 避免启动 20 秒后才点面板仍要现场等一次联网+摘要。
    try:
        from agent.tools import _news_cached
        cached = _news_cached()
    except Exception:
        cached = None
    if cached:
        return ok(cached)

    try:
        return ok(get_hotspots())
    except NewsError as exc:
        # 外部搜索/摘要失败统一为可读中文；调度器不会把它标记为已播报。
        return fail(str(exc), 503)

"""时事热点接口：真实联网搜索与来源约束摘要。"""

from fastapi import APIRouter

from news_service import NewsError, get_hotspots
from response import fail, ok

router = APIRouter(prefix="/api/news", tags=["新闻热点"])


@router.get("/hotspots")
def hotspots():
    try:
        return ok(get_hotspots())
    except NewsError as exc:
        # 外部搜索/摘要失败统一为可读中文；调度器不会把它标记为已播报。
        fail(str(exc), 503)

from fastapi import APIRouter, HTTPException
from typing import Optional
from schemas import EventCreate, EventUpdate
from response import ok, fail
from crud import (
    add_event, get_event_by_id, get_all_events,
    get_events_by_date, get_events_by_month,
    update_event, delete_event, search_events
)
from enrichment import get_month_enrichment
from conflict import check_conflict, describe_conflicts   # Day3 新增

router = APIRouter(prefix="/api/events", tags=["事件管理"])


def _conflict_409(conflicts):
    """统一 409 响应体（沿用 Day1 的 {status,message,data} 信封）。"""
    return HTTPException(status_code=409, detail={
        "status": "error",
        "message": describe_conflicts(conflicts),
        "data": {"conflicts": conflicts},
    })


@router.get("")
def list_events(
    date:    Optional[str] = None,
    year:    Optional[int] = None,
    month:   Optional[int] = None,
    keyword: Optional[str] = None,
):
    if keyword and date:
        return ok(search_events(keyword, date))
    if keyword:
        return ok(search_events(keyword))
    if date:
        return ok(get_events_by_date(date))
    if year and month:
        return ok(get_events_by_month(year, month))
    return ok(get_all_events())


@router.get("/{event_id}")
def get_event(event_id: int):
    event = get_event_by_id(event_id)
    if not event:
        fail("事件不存在", 404)
    return ok(event)


@router.post("")
def create_event(body: EventCreate, force: bool = False):
    """创建事件。默认做防冲突检查；force=true 时无视冲突强制写入。"""
    if not force:
        conflicts = check_conflict(body.event_date, body.event_time)
        if conflicts:
            raise _conflict_409(conflicts)
    eid = add_event(body.title, body.event_date, body.event_time,
                    body.description, body.category, body.reminder)
    return ok(get_event_by_id(eid), "事件已创建")


@router.put("/{event_id}")
def modify_event(event_id: int, body: EventUpdate, force: bool = False):
    """修改事件。改了时间会重新做冲突检查（排除自身）；Day1 已自动重置 reminded。"""
    cur = get_event_by_id(event_id)
    if not cur:
        fail("事件不存在", 404)
    fields = body.model_dump(exclude_none=True)
    if not fields:
        fail("没有可更新的字段")

    if ("event_date" in fields or "event_time" in fields) and not force:
        # 缺一边时用现有值补全后再判冲突
        new_date = fields.get("event_date", cur["event_date"])
        new_time = fields.get("event_time", cur["event_time"])
        conflicts = check_conflict(new_date, new_time, exclude_id=event_id)
        if conflicts:
            raise _conflict_409(conflicts)

    update_event(event_id, **fields)   # 改日期/时间时 Day1 已自动 reminded=0
    return ok(get_event_by_id(event_id), "事件已更新")


@router.delete("/{event_id}")
def remove_event(event_id: int):
    if not delete_event(event_id):
        fail("事件不存在", 404)
    return ok(msg="事件已删除")


@router.get("/enrich/{year}/{month}")
def calendar_enrich(year: int, month: int):
    """返回指定月份的农历、节气、节假日富化数据"""
    data = get_month_enrichment(year, month)
    return ok(data)

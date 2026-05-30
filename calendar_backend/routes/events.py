from fastapi import APIRouter
from typing import Optional
from schemas import EventCreate, EventUpdate
from response import ok, fail
from crud import (
    add_event, get_event_by_id, get_all_events,
    get_events_by_date, get_events_by_month,
    update_event, delete_event, search_events
)
from enrichment import get_month_enrichment

router = APIRouter(prefix="/api/events", tags=["事件管理"])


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
def create_event(body: EventCreate):
    eid   = add_event(body.title, body.event_date, body.event_time,
                      body.description, body.category, body.reminder)
    event = get_event_by_id(eid)
    return ok(event, "事件已创建")


@router.put("/{event_id}")
def modify_event(event_id: int, body: EventUpdate):
    if not get_event_by_id(event_id):
        fail("事件不存在", 404)
    fields = body.model_dump(exclude_none=True)
    if not fields:
        fail("没有可更新的字段")
    update_event(event_id, **fields)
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

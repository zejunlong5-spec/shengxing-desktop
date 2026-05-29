# routes/stations.py —— 车站查询接口（供前端下拉选择）

from fastapi import APIRouter, Query
from response import ok
from crud import get_stations, get_stations_by_city, get_cities, get_station_by_code

router = APIRouter(prefix="/api/stations", tags=["车站数据"])


@router.get("")
def list_stations(
    type: str = Query(None, alias="type", description="train | metro"),
    city: str = Query(None, description="城市名"),
    keyword: str = Query(None, description="站名/城市模糊搜索"),
):
    """
    查询车站列表，供前端下拉选择。

    支持过滤：
      ?type=train    只查火车站
      ?type=metro    只查地铁站
      ?city=北京     限定城市
      ?keyword=南    模糊搜索站名或城市
    """
    rows = get_stations(station_type=type, city=city, keyword=keyword)
    return ok(rows)


@router.get("/cities")
def list_cities(
    type: str = Query(None, alias="type", description="train | metro"),
):
    """返回所有有车站的城市列表（供前端城市选择器）。"""
    cities = get_cities(station_type=type)
    return ok(cities)


@router.get("/by-city/{city}")
def stations_by_city(
    city: str,
    type: str = Query(None, alias="type"),
):
    """查某城市全部车站。"""
    rows = get_stations_by_city(city, station_type=type)
    return ok(rows)


@router.get("/by-code/{code}")
def station_by_code(code: str):
    """根据电报码反查车站信息。"""
    row = get_station_by_code(code)
    return ok(row) if row else ok(None, "未找到")

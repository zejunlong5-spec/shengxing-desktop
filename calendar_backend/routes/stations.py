# routes/stations.py —— 车站查询接口（供前端下拉选择）

from fastapi import APIRouter, Query
from response import ok
from crud import (
    get_stations,
    get_stations_by_city,
    get_cities,
    get_countries,
    get_station_by_code,
    resolve_station_query,
    refresh_stations,
)

router = APIRouter(prefix="/api/stations", tags=["车站数据"])


@router.get("/countries")
def list_countries(
    type: str = Query(None, alias="type", description="train | metro | airport"),
):
    """返回有车站/机场的国家列表（中国置顶），供前端「国家」下拉。"""
    return ok(get_countries(station_type=type))


@router.get("")
def list_stations(
    type: str = Query(None, alias="type", description="train | metro | airport"),
    country: str = Query(None, description="国家名，如 中国 / 日本"),
    city: str = Query(None, description="城市名"),
    keyword: str = Query(None, description="站名/城市/代码/国家模糊搜索"),
):
    """
    查询车站/机场列表，供前端下拉选择。

    支持过滤：
      ?type=train      只查火车站
      ?type=metro      只查地铁站
      ?type=airport    只查机场
      ?country=日本    限定国家
      ?city=北京       限定城市
      ?keyword=南      模糊搜索站名/城市/代码/国家
    """
    rows = get_stations(station_type=type, country=country, city=city, keyword=keyword)
    return ok(rows)


@router.post("/refresh")
def refresh_station_data():
    """手动刷新全国车站/机场数据（12306 + 民航局 + OurAirports 全球），返回写入条数。"""
    count = refresh_stations(force=True)
    return ok({"count": count})


@router.get("/cities")
def list_cities(
    type: str = Query(None, alias="type", description="train | metro | airport"),
    country: str = Query(None, description="限定国家"),
):
    """返回有车站的城市列表（可按国家过滤），供前端城市选择器。"""
    cities = get_cities(station_type=type, country=country)
    return ok(cities)


@router.get("/by-city/{city}")
def stations_by_city(
    city: str,
    type: str = Query(None, alias="type"),
    country: str = Query(None, description="限定国家"),
):
    """查某城市全部车站（可按国家过滤，避免跨国同名城市混淆）。"""
    rows = get_stations_by_city(city, station_type=type, country=country)
    return ok(rows)


@router.get("/resolve")
def resolve_station(
    name: str = Query(..., min_length=1, description="城市、站名、机场名或代码"),
    type: str = Query("train", alias="type", description="train | airport"),
    country: str = Query(None, description="限定国家"),
    city: str = Query(None, description="已知城市时限定范围"),
):
    """把语音/手工输入解析为标准城市、站点或歧义候选，供表单回填和查票使用。

    name 放在查询参数中，避免机场名里的 "/" 等字符被当成路径分隔符。
    """
    return ok(resolve_station_query(name, station_type=type, country=country, city=city))


@router.get("/by-code/{code}")
def station_by_code(code: str):
    """根据电报码反查车站信息。"""
    row = get_station_by_code(code)
    return ok(row) if row else ok(None, "未找到")

"""行程语音 HTTP 契约：查询参数、站点代码与响应字段不能在路由层丢失。"""
import io
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from db import get_db


def test_recognize_trip_returns_codes_and_airport_mode(monkeypatch):
    from routes import voice as voice_routes

    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stations"
            "(city,station_name,station_code,station_type,country,priority) "
            "VALUES ('武汉','武汉天河国际机场','WUH','airport','中国',90)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO stations"
            "(city,station_name,station_code,station_type,country,priority) "
            "VALUES ('成都','成都天府国际机场','TFU','airport','中国',90)"
        )

    async def fake_parse(text, mode="train"):
        assert mode == "airport"
        return {
            "intent": "trip",
            "method": "llm",
            "trip": {
                "from_station": "武汉天河机场",
                "to_station": "成都天府机场",
                "date": "2026-12-12",
                "dates": ["2026-12-12"],
            },
        }

    monkeypatch.setattr(voice_routes, "recognize_audio",
                        lambda data: SimpleNamespace(text="武汉到成都天府的机票", confidence=0.99))
    monkeypatch.setattr("nlp_parser.parse_trip_with_llm", fake_parse)

    app = FastAPI()
    app.include_router(voice_routes.router)
    client = TestClient(app)
    response = client.post(
        "/api/voice/recognize-trip?mode=airport",
        files={"file": ("trip.wav", io.BytesIO(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32), "audio/wav")},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["mode"] == "airport"
    assert data["from_code"] == "WUH"
    assert data["to_code"] == "TFU"
    assert data["from_station"] == "武汉天河国际机场"
    assert data["to_station"] == "成都天府国际机场"

    with get_db() as conn:
        conn.execute("DELETE FROM stations WHERE station_code IN ('WUH','TFU')")


def test_train_voice_missing_origin_uses_home_city(monkeypatch):
    from agenda.travel import DEFAULT_HOME_CITY
    from routes.voice import _from_trip_result

    result = _from_trip_result({
        "trip": {"to_station": "南京站", "date": "2026-12-12"},
        "method": "rule",
    }, raw_text="明天去南京的高铁")

    assert result["from_station"]
    assert result["from_code"]
    assert result["to_code"] == "NJH"
    assert result["from_city"] == DEFAULT_HOME_CITY


def test_parse_trip_with_llm_logging_does_not_crash(monkeypatch):
    """回归：f-string 表达式里的 {{}} 会被解析成 { {} }（含不可哈希 dict 的集合），
    抛 TypeError: unhashable type: 'dict'，使整条行程语音 LLM 路径崩溃并降级到规则兜底。"""
    import asyncio

    import nlp_parser

    async def fake_chat_json(messages, *, system=None, **kwargs):
        return {
            "intent": "trip",
            "confidence": 0.9,
            "trip": {
                "from_station": "南京站",
                "to_station": "武汉东",
                "from_city": "南京",
                "to_city": "武汉",
                "date": "2026-12-12",
            },
        }

    monkeypatch.setattr(nlp_parser, "chat_json", fake_chat_json)

    res = asyncio.run(nlp_parser.parse_trip_with_llm("明天南京站到武汉东", mode="train"))
    assert res["method"] == "llm"
    assert res["intent"] == "trip"
    assert (res.get("trip") or {}).get("from_station") == "南京站"

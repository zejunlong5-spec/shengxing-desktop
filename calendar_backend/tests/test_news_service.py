"""时事热点：来源清洗、LLM 映射、请求与错误边界的离线测试。"""

from datetime import datetime
from types import SimpleNamespace
import json
import urllib.error

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import news_service
from news_service import (
    NewsError,
    format_news_speech,
    get_hotspots,
    normalize_search_results,
    summarize_news,
)

NOW = datetime(2026, 12, 11, 8, 0)


def make_payload():
    return {
        "search_result": [
            {
                "title": "国产大飞机完成新航线试飞",
                "link": "https://news.example.com/a?utm_source=test",
                "content": "记者从相关部门获悉，国产大飞机近日顺利完成新航线试飞任务，各项指标表现稳定，后续将按计划推进商业运营准备工作，为旅客提供更多出行选择。",
                "media": "示例新闻网",
                "publish_date": "2026-12-11 07:30",
            },
            {
                "title": "国产大飞机完成新航线试飞",
                "link": "https://news.example.com/a",
                "content": "重复标题。",
                "media": "重复来源",
                "publish_date": "2026-12-11",
            },
            {
                "title": "没有链接",
                "link": "",
                "content": "不应采用。",
            },
            {
                "title": "明显旧闻",
                "link": "https://news.example.com/old",
                "content": "旧内容。",
                "publish_date": "2026-12-01",
            },
        ]
    }


def test_normalize_filters_deduplicates_and_preserves_sources():
    items = normalize_search_results(make_payload(), NOW)
    assert len(items) == 1
    assert items[0]["title"] == "国产大飞机完成新航线试飞"
    assert items[0]["url"] == "https://news.example.com/a"
    assert items[0]["media"] == "示例新闻网"
    assert items[0]["published_at"] == "2026-12-11"


def test_empty_or_invalid_search_is_not_fabricated():
    with pytest.raises(NewsError):
        normalize_search_results({}, NOW)
    with pytest.raises(NewsError):
        normalize_search_results({"search_result": []}, NOW)


def test_summary_only_maps_to_real_sources_and_limits_five():
    sources = [
        {"title": f"行业新闻{i}", "summary": f"行业新闻事实{i}已经正式发布并产生影响。", "url": f"https://e.test/{i}",
         "media": "来源", "published_at": "2026-12-11"}
        for i in range(1, 9)
    ]
    raw_items = []
    for i in range(1, 8):
        raw_items.append({
            "title": f"行业新闻{i}",
            "summary": f"行业新闻事实{i}已经正式发布。",
            "source_index": i if i <= 5 else 999,
        })
    # 混入缺摘要与非法来源，均必须丢弃。
    raw_items.extend([
        {"title": "编造", "summary": "没有真实来源。", "source_index": 100},
        {"title": "缺摘要", "summary": "", "source_index": 1},
    ])
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append((messages, kwargs))
        return SimpleNamespace(content=json.dumps({"items": raw_items}, ensure_ascii=False))

    items = summarize_news(sources, llm_chat=fake_chat)
    assert len(items) == 5
    assert [x["source_index"] for x in items] == [1, 2, 3, 4, 5]
    assert all(x["url"] == f"https://e.test/{x['source_index']}" for x in items)
    assert len(calls) == 1
    assert calls[0][1]["max_retries"] == 0
    speech = format_news_speech(items)
    assert speech.startswith("今天的时事热点。第一条")
    assert "https://" not in speech


@pytest.mark.parametrize("content", [
    "not json",
    "```json\n{\"wrong\": []}\n```",
    "{\"items\": []}",
    "{\"items\": [{\"title\":\"无来源\",\"summary\":\"编造\",\"source_index\":2}]}",
])
def test_invalid_or_unsupported_llm_output_fails(content):
    sources = [{"title": "素材", "summary": "事实", "url": "https://e.test/1",
                "media": "来源", "published_at": "2026-12-11"}]

    def fake_chat(*args, **kwargs):
        return SimpleNamespace(content=content)

    with pytest.raises(NewsError):
        summarize_news(sources, llm_chat=fake_chat)


def test_invented_number_or_empty_evidence_is_dropped():
    sources = [
        {"title": "新能源汽车出口增长", "summary": "前11个月汽车出口首次突破1000万辆。",
         "url": "https://e.test/1", "media": "来源", "published_at": "2026-12-11"},
        {"title": "只有标题没有正文", "summary": "", "url": "https://e.test/2",
         "media": "来源", "published_at": "2026-12-11"},
    ]
    raw = {"items": [
        {"title": "新能源汽车出口增长", "summary": "出口突破2000万辆。", "source_index": 1},
        {"title": "只有标题没有正文", "summary": "添加来源中没有的事实。", "source_index": 2},
    ]}

    def fake_chat(*args, **kwargs):
        return SimpleNamespace(content=json.dumps(raw, ensure_ascii=False))

    with pytest.raises(NewsError, match="可核查"):
        summarize_news(sources, llm_chat=fake_chat)


def test_copied_title_does_not_validate_unrelated_summary():
    sources = [{
        "title": "崇太长江隧道贯通",
        "summary": "盾构隧道建设完成，高铁过江将不减速。",
        "url": "https://e.test/tunnel", "media": "来源", "published_at": "2026-12-11",
    }]
    raw = {"items": [{
        "title": "崇太长江隧道贯通",
        "summary": "今日股市大幅上涨，投资者情绪乐观。",
        "source_index": 1,
    }]}

    def fake_chat(*args, **kwargs):
        return SimpleNamespace(content=json.dumps(raw, ensure_ascii=False))

    with pytest.raises(NewsError):
        summarize_news(sources, llm_chat=fake_chat)


def test_full_width_structural_punctuation_is_repaired_without_changing_facts():
    sources = [{"title": "科技新闻发布", "summary": "科技新闻真实摘要。", "url": "https://e.test/1",
                "media": "来源", "published_at": "2026-12-11"}]
    malformed = '```json\n{"items":[{"title":"科技新闻”，“summary":"真实摘要。","source_index":1}]}\n```'

    def fake_chat(*args, **kwargs):
        return SimpleNamespace(content=malformed)

    items = summarize_news(sources, llm_chat=fake_chat)
    assert items[0]["title"] == "科技新闻"
    assert items[0]["summary"] == "真实摘要。"
    assert items[0]["url"] == "https://e.test/1"


def test_search_request_uses_recent_day_and_never_logs_key(monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "test-secret")
    # 本测试只校验搜索请求格式；RSS 取材由独立请求发出，打桩隔离。
    monkeypatch.setattr(news_service, "_fetch_rss_sources", lambda now: [])
    captured = {"bodies": []}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(make_payload(), ensure_ascii=False).encode("utf-8")

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["headers"] = dict(req.header_items())
        body = json.loads(req.data.decode("utf-8"))
        captured["body"] = body
        captured["bodies"].append(body)
        return FakeResponse()

    monkeypatch.setattr(news_service.urllib.request, "urlopen", fake_urlopen)
    items = news_service._search_web(NOW)
    assert len(items) == 1
    assert captured["url"].endswith("/web_search")
    assert captured["timeout"] == 10
    assert captured["body"]["search_recency_filter"] == "oneDay"
    assert captured["body"]["search_intent"] is False
    assert len(captured["bodies"]) == 2
    assert "科技" in captured["bodies"][1]["search_query"]
    assert captured["headers"]["Authorization"] == "Bearer test-secret"


def test_missing_key_and_http_401_are_safe_errors(monkeypatch):
    monkeypatch.delenv("ZHIPU_API_KEY", raising=False)
    with pytest.raises(NewsError, match="ZHIPU_API_KEY"):
        news_service._search_web(NOW)

    monkeypatch.setenv("ZHIPU_API_KEY", "test-secret")

    def raise_401(*args, **kwargs):
        raise urllib.error.HTTPError("https://example.com", 401, "unauthorized", {}, None)

    monkeypatch.setattr(news_service.urllib.request, "urlopen", raise_401)
    with pytest.raises(NewsError, match="未授权或额度不足"):
        news_service._search_web(NOW)


def test_route_returns_news_and_maps_failure_to_503(monkeypatch):
    from routes.news import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    monkeypatch.setattr(news_service, "_search_web", lambda now: [])
    # get_hotspots 在空素材时由摘要层拒绝，不调用真实 LLM。
    response = client.get("/api/news/hotspots")
    assert response.status_code == 503
    assert response.json()["detail"]["status"] == "error"

    monkeypatch.setattr("routes.news.get_hotspots", lambda: {
        "text": "今天的时事热点。第一条，测试。",
        "items": [{"title": "测试", "url": "https://e.test/1"}],
        "method": "web_search+llm",
    })
    response = client.get("/api/news/hotspots")
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    assert response.json()["data"]["items"][0]["url"] == "https://e.test/1"

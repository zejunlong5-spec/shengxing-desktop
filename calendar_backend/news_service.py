"""每日时事热点：真实联网搜索 + 受来源约束的中文摘要。

搜索使用智谱 Web Search API，摘要走项目当前选择的 LLM。模型只能引用搜索素材，
不允许用模型记忆补新闻；任何无法映射回搜索结果的条目都会被丢弃。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any

from loguru import logger

_SEARCH_URL = "https://open.bigmodel.cn/api/paas/v4/web_search"
_SEARCH_TIMEOUT = 10.0
_SEARCH_COUNT = 10
_MAX_SOURCES = 18
_AUTHORITATIVE_MEDIA = (
    "新华社", "新华网", "人民日报", "人民网", "央视", "中央广播电视", "中国新闻网", "中新网",
    "光明网", "经济日报", "中国政府网", "国务院", "环球网", "澎湃新闻", "界面新闻", "财新",
    "科技日报", "中国科学报", "工人日报", "法治日报", "参考消息", "国际在线", "中国日报",
)
_REPUTABLE_TECH_MEDIA = ("36氪", "极客公园", "量子位", "机器之心", "IT之家", "快科技", "中关村在线")
_MAX_ITEMS = 5
_MAX_CONTENT_CHARS = 2000

_SYSTEM_PROMPT = """你是面向老人与视障用户的中文新闻编辑。只能依据用户给出的搜索素材筛选和改写新闻，不得使用素材之外的事实，不得编造日期、数字、人物或来源。
规则：
1. 挑选最多 5 条最重要、适合口语收听的综合热点，兼顾国内、国际、社会民生与科技；同一事件只保留一条。绝对不要两条新闻讲相同或相似的事件。
2. 每条先用 12—24 字点明标题，再用 80—200 字写详细摘要。摘要必须足够长——讲清事件是什么、发生在何时何地、有什么关键数字或人物、为什么值得关注，必要时带一点背景语境。**不要只写一句话**。
3. 避免标题党、评论腔、猜测、Markdown 和 URL。
4. 严格只输出 JSON，不要代码围栏或解释：
{"items":[{"title":"不超过30字的标题","summary":"80-200字的详细口语摘要","source_index":1}]}
source_index 必须是下方素材的真实序号（从 1 开始）。"""


class NewsError(RuntimeError):
    """可安全展示给用户的新闻获取/整理失败。"""


def _clean(value: Any, limit: int = 500) -> str:
    if not isinstance(value, (str, int, float)):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def _canonical_url(value: str) -> str:
    url = _clean(value, 1000)
    if not re.match(r"^https?://", url, re.I):
        return ""
    # 去掉常见追踪参数；保留普通查询参数，避免误伤新闻文章 ID。
    url = re.sub(r"([?&])(?:utm_[^=&]+|from|spm)=[^&]*&?", r"\1", url, flags=re.I)
    return url.replace("?&", "?").rstrip("?&")


def _parse_publish_date(value: str) -> str:
    text = _clean(value, 40)
    match = re.search(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})", text)
    if not match:
        return ""
    try:
        return datetime(int(match[1]), int(match[2]), int(match[3])).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _is_obviously_old(publish_date: str, now: datetime) -> bool:
    if not publish_date:
        return False  # 搜索引擎未给日期时不臆测；oneDay 已限制检索范围。
    try:
        published = datetime.strptime(publish_date, "%Y-%m-%d")
    except ValueError:
        return False
    return published.date() < (now - timedelta(days=2)).date()


def normalize_search_results(payload: dict[str, Any], now: datetime | None = None) -> list[dict[str, Any]]:
    """清洗、去重搜索素材；保留可点击 URL，过滤旧闻与无链接结果。"""
    now = now or datetime.now()
    raw_items = payload.get("search_result") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        raise NewsError("新闻搜索响应格式异常，请稍后再试。")
    if not raw_items:
        raise NewsError("暂时没有检索到可核查的新闻，请稍后再试。")

    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        url = _canonical_url(raw.get("link", ""))
        title = _clean(raw.get("title"), 160)
        if not url or not title:
            continue
        publish_date = _parse_publish_date(raw.get("publish_date", ""))
        if _is_obviously_old(publish_date, now):
            continue
        url_key = url.lower().rstrip("/")
        title_key = re.sub(r"[\s\u3000\W_]+", "", title).lower()[:80]
        if url_key in seen_urls or (title_key and title_key in seen_titles):
            continue
        seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        items.append({
            "title": title,
            "summary": _clean(raw.get("content", ""), _MAX_CONTENT_CHARS),
            "url": url,
            "media": _clean(raw.get("media", ""), 60) or "网络来源",
            "published_at": publish_date or _clean(raw.get("publish_date", ""), 40),
        })
    return items[:_MAX_SOURCES]


def _source_rank(item: dict[str, Any]) -> int:
    media = item.get("media", "")
    url = item.get("url", "").lower()
    title = item.get("title", "")
    if any(name in media for name in _AUTHORITATIVE_MEDIA) or any(domain in url for domain in (
        "news.cn", "xinhuanet.com", "people.com.cn", "cctv.com", "chinanews.com",
        "gov.cn", "gmw.cn", "economicdaily.com", "thepaper.cn", "jiemian.com",
        "stdaily.com", "cas.cn", "cnr.cn", "cri.cn", "chinadaily.com.cn",
    )):
        return 0
    if any(name in media for name in _REPUTABLE_TECH_MEDIA):
        return 1
    if re.search(r"简报|早报|晚报|60秒|微报|读报|新闻看点|知天下|分钟速读", title):
        return 9  # 简报模板类排最底，summarize 时过滤
    return 2


def _is_newsletter_template(item: dict[str, Any]) -> bool:
    """检测简报/模板/一分钟速读等伪新闻源。"""
    media = item.get("media", "")
    title = item.get("title", "")
    summary = item.get("summary", "")
    # 标题含模板关键词
    if re.search(r"简报|早报|晚报|60秒|微报|读报|新闻看点|知天下|分钟速读|每日速递|今日要闻|快讯|速览", title):
        return True
    # 媒体含模板关键词
    if re.search(r"简报|微报|速读|快报|速递|快讯|融媒|发布", media):
        return True
    # 摘要非常短（模板类每条一般只有 10-30 字）
    if len(summary) > 0 and len(summary) < 40:
        return True
    return False


def _request_search(query: str, now: datetime, api_key: str, suffix: str) -> dict[str, Any]:
    body = json.dumps({
        "search_query": query[:70],
        "search_engine": "search_std",
        "search_intent": False,
        "count": _SEARCH_COUNT,
        "search_recency_filter": "oneDay",
        "content_size": "medium",
        "request_id": f"news-{now:%Y%m%d%H%M%S}-{os.getpid()}-{suffix}",
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        _SEARCH_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ShengXing/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_SEARCH_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        # 不把供应商响应原文返回给前端，避免回显敏感请求信息。
        logger.warning("news search HTTP {}", exc.code)
        if exc.code in (401, 403):
            raise NewsError("新闻搜索服务未授权或额度不足，请检查智谱 API Key。") from exc
        if exc.code == 429:
            raise NewsError("新闻搜索当前较繁忙，请稍后再试。") from exc
        raise NewsError("新闻搜索暂时不可用，请稍后再试。") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        logger.warning("news search failed: {}", type(exc).__name__)
        raise NewsError("联网搜索失败，请检查网络后稍后再试。") from exc

    if isinstance(payload, dict) and payload.get("error"):
        logger.warning("news search returned error envelope")
        raise NewsError("新闻搜索暂时不可用，请稍后再试。")
    return payload


def _search_web(now: datetime) -> list[dict[str, Any]]:
    api_key = os.getenv("ZHIPU_API_KEY", "").strip()
    if not api_key:
        raise NewsError("时事热点需要智谱搜索服务，请先配置 ZHIPU_API_KEY。")

    date_text = f"{now:%Y年%m月%d日}"
    queries = [
        f"{date_text} 今日要闻 国内 国际 社会民生 新华社 人民日报",
        f"{date_text} 今日科技 人工智能 科研 产业",
    ]
    merged: list[dict[str, Any]] = []
    errors = 0
    for index, query in enumerate(queries):
        try:
            payload = _request_search(query, now, api_key, f"q{index}")
            merged.extend(normalize_search_results(payload, now))
        except NewsError:
            errors += 1
            if index == 0:
                raise
    if not merged and errors == len(queries):
        raise NewsError("暂时没有检索到可核查的新闻，请稍后再试。")

    # 跨查询去重；优先权威/垂直媒体，同等级保留搜索返回顺序。
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in merged:
        key = item["url"].lower().rstrip("/")
        title_key = re.sub(r"[\s\W_]+", "", item["title"]).lower()[:80]
        if key in seen or title_key in seen:
            continue
        seen.add(key)
        seen.add(title_key)
        unique.append(item)
    unique.sort(key=_source_rank)
    # 过滤掉简报/模板类伪新闻（它们的摘要极短、来源单一，LLM 会照着模板瞎编）
    before_filter = [(i+1, s['media'], len(s['summary']), _source_rank(s)) for i,s in enumerate(unique[:10])]
    logger.info("news sources before template filter (top 10): {}", before_filter)
    unique = [item for item in unique if not _is_newsletter_template(item)]
    logger.info("news sources after template filter (count={}): {}", len(unique), [(i+1, s['media'], len(s['summary']), _source_rank(s)) for i,s in enumerate(unique[:10])])
    if not unique:
        raise NewsError("暂时没有检索到可核查的新闻，请稍后再试。")
    return unique[:_MAX_SOURCES]


def _repair_common_json_punctuation(text: str) -> str:
    """只修复模型常见的全角结构标点，不猜测或补写任何新闻内容。

    glm-4-flash 偶发输出 `"title":"新闻”，“summary":...`：值尾和下一个键名
    被写成中文引号/逗号。仅替换这些紧邻 JSON 分隔符的明确形态。
    """
    return (text.replace("”，“", '","')
                .replace("”，\"", '","')
                .replace("\"，“", '","')
                .replace("“title”", '"title"')
                .replace("“summary”", '"summary"')
                .replace("“source_index”", '"source_index"'))


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = _clean(raw, 20_000)
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = re.search(r"\{.*\}", text, re.S)
    if match and match.group(0) != text:
        candidates.append(match.group(0))
    candidates.extend(_repair_common_json_punctuation(candidate) for candidate in list(candidates))

    value = None
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            break
        except json.JSONDecodeError:
            continue
    if value is None:
        raise NewsError("新闻摘要格式异常，请稍后再试。")
    if not isinstance(value, dict) or not isinstance(value.get("items"), list):
        raise NewsError("新闻摘要格式异常，请稍后再试。")
    return value


def _digits(text: str) -> set[str]:
    values = {re.sub(r"[,，\s]", "", value) for value in re.findall(r"\d[\d,，]*(?:\.\d+)?%?", text)}
    # 常见中文数量写法也必须在素材中出现，防止把“两千”改成“一千”。
    values.update(re.findall(r"[一二两三四五六七八九十百千万亿]+(?:余|多)?(?:万辆|万人|亿元|元|岁|个|条|次|%)", text))
    return values


def _has_source_evidence(title: str, summary: str, source: dict[str, Any]) -> bool:
    """数字必须见于素材，摘要必须与来源正文有事实重合。

    标题可对应原标题，但不能只照抄标题、另写无关摘要。
    这不是完整的自然语言蕴含证明；无法通过时宁可少播/失败。
    """
    body = _clean(source.get("summary", ""), _MAX_CONTENT_CHARS)
    if len(body) < 8:
        return False
    evidence = f"{source.get('title', '')} {body}"
    if not _digits(f"{title}{summary}").issubset(_digits(evidence)):
        return False

    stop_words = {
        "今天", "今日", "新闻", "热点", "记者", "报道", "表示", "指出", "强调", "相关",
        "进行", "已经", "正在", "可以", "一个", "一些", "我国", "中国", "国际", "国内",
        "重要", "主要", "方面", "情况", "工作", "发展", "推动", "提升", "持续", "进一步",
    }

    def terms(text: str) -> set[str]:
        chunks = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9.+_-]{2,}", text)
        out: set[str] = set()
        for chunk in chunks:
            if chunk in stop_words:
                continue
            if len(chunk) <= 6:
                out.add(chunk)
            # 长中文句没有分词依赖；加入相邻二字词，用于事实重合检查。
            out.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
        return {term for term in out if term not in stop_words}

    summary_terms = terms(summary)
    body_terms = terms(body)
    overlap = summary_terms & body_terms
    # AI 会同义改写，不能要求连续短语完全一致；除两组二元词外，
    # 允许一个长度 >=3 的完整事实词（如“新能源汽车”“隧道”）作为主题重合。
    return any(len(term) >= 3 for term in overlap) or len(overlap) >= 2


def summarize_news(sources: list[dict[str, Any]], llm_chat=None) -> list[dict[str, Any]]:
    """调用 LLM 并把每条摘要严格映射回一个真实搜索来源。"""
    if not sources:
        raise NewsError("没有可用于摘要的新闻素材。")
    if llm_chat is None:
        from agent.llm import chat_sync as llm_chat

    source_input = [
        {
            "source_index": index,
            "title": item["title"],
            "media": item["media"],
            "published_at": item["published_at"],
            "content": item["summary"],
        }
        for index, item in enumerate(sources, start=1)
    ]
    try:
        response = llm_chat(
            [{"role": "user", "content": json.dumps(source_input, ensure_ascii=False)}],
            system=_SYSTEM_PROMPT,
            max_tokens=2500,
            temperature=0.5,
            timeout=40.0,
            max_retries=0,
        )
    except Exception as exc:
        logger.warning("news summary LLM failed: {}", type(exc).__name__)
        raise NewsError("新闻整理服务暂时不可用，请稍后再试。") from exc

    parsed = _extract_json_object(getattr(response, "content", "") or "")
    selected: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    seen_events: set[str] = set()  # 按事件去重（标题相似 + 来源不同 → 同事件）
    for raw in parsed["items"]:
        if not isinstance(raw, dict):
            continue
        title = _clean(raw.get("title"), 60)
        summary = _clean(raw.get("summary"), 500)
        try:
            source_index = int(raw.get("source_index"))
        except (TypeError, ValueError):
            continue
        if not title or not summary or not (1 <= source_index <= len(sources)):
            continue
        source = sources[source_index - 1]
        if not _has_source_evidence(title, summary, source):
            logger.info("news item dropped: insufficient source evidence index={}", source_index)
            continue
        title_key = re.sub(r"[\s\W_]+", "", title).lower()
        if title_key in seen_titles:
            continue
        seen_titles.add(title_key)
        selected.append({
            "title": title,
            "summary": summary,
            "source_index": source_index,
            "source_name": source["media"],
            "source_title": source["title"],
            "url": source["url"],
            "published_at": source["published_at"],
        })
        if len(selected) >= _MAX_ITEMS:
            break

    if not selected:
        raise NewsError("没有生成可核查的新闻摘要，请稍后再试。")
    return selected


def format_news_speech(items: list[dict[str, Any]]) -> str:
    ordinals = ("一", "二", "三", "四", "五")
    parts = ["今天的时事热点"]
    for index, item in enumerate(items[:_MAX_ITEMS]):
        ordinal = ordinals[index] if index < len(ordinals) else str(index + 1)
        title = _clean(item.get("title"), 60).rstrip("。！？!?；;")
        summary = _clean(item.get("summary"), 240).rstrip("。！？!?；;")
        parts.append(f"第{ordinal}条，{title}。{summary}。")
    return "。".join(parts[:1]) + "。" + "".join(parts[1:])


def get_hotspots(now: datetime | None = None, llm_chat=None) -> dict[str, Any]:
    now = now or datetime.now()
    sources = _search_web(now)
    items = summarize_news(sources, llm_chat=llm_chat)
    return {
        "text": format_news_speech(items),
        "items": items,
        "source_count": len(sources),
        "generated_at": now.isoformat(timespec="seconds"),
        "method": "web_search+llm",
    }

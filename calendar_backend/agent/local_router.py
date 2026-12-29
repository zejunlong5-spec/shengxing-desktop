"""agent/local_router.py —— 可选的本地学生模型「首轮工具路由」。

用途：把首轮 user -> tool_call 的决策交给本地 Qwen1.5B+LoRA（LLaMA-Factory API），
省掉一次云端老师调用。默认**关闭**，由环境变量显式开启：

    SHENGXING_LOCAL_ROUTER_ENABLED=1
    SHENGXING_LOCAL_ROUTER_URL=http://127.0.0.1:8001/v1
    SHENGXING_LOCAL_ROUTER_MODEL=gpt-3.5-turbo

安全设计：
- 只在「新会话第一轮」使用（v10 训练样本是单轮，无历史）；后续多轮仍走完整老师。
- 只接受只读/低风险白名单工具；create/update/delete 等写操作一律回退老师。
- 学生用的是无参数精简 schema，可能幻觉出 unit/flight/origin 等字段；执行前按
  真实工具 schema 做别名映射 + 丢弃未知字段 + 必填校验，不合格就回退老师。
- 本地判「无工具」、超时、异常、多工具调用 → 返回 None，由 run_agent 静默回退。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional
from urllib.parse import urlsplit, urlunsplit

from loguru import logger

# 允许本地预执行的工具：v1 只放只读查询 + 导航。
# remember/set_location 会写长期记忆或改会话锚点，暂不自动执行（回退老师更安全）；
# create/update/delete 等日程写操作一律禁止。
ALLOWED_TOOLS = {
    "get_current_time", "query_events", "query_weather", "get_location",
    "search_poi", "navigate_to", "recall", "query_flight_status",
}

# 真实工具接受的字段（与 agent/tools.py 对齐）
SCHEMA: Dict[str, set] = {
    "get_current_time": set(),
    "query_events": {"date", "year", "month", "start_date", "end_date", "keyword"},
    "query_weather": {"city"},
    "get_location": set(),
    "search_poi": {"keyword", "city"},
    "navigate_to": {"destination"},
    "set_location": {"address"},
    "remember": {"category", "key", "value"},
    "recall": {"category", "key", "query"},
    "query_flight_status": {"flight_no", "date", "dep", "arr"},
}

# 学生常见幻觉字段 → 真实字段
ALIASES: Dict[str, Dict[str, str]] = {
    "query_flight_status": {"flight": "flight_no", "flight_number": "flight_no", "no": "flight_no"},
    "search_poi": {"query": "keyword", "keyword": "keyword", "city": "city"},
    "navigate_to": {"destination": "destination", "target": "destination", "place": "destination"},
    "set_location": {"location": "address", "address": "address", "place": "address"},
    "remember": {"fact": "value", "content": "value", "memory": "value", "mem_key": "key"},
    "recall": {"keyword": "query", "q": "query"},
    "query_weather": {"city": "city", "location": "city"},
}

# gct 只在句子真的涉及时间时采信，防止「讲个笑话」被误路由成查时间
_TIME_HINT = re.compile(
    r"(现在|今天|明天|后天|大后天|昨天|下周|上周|这周|周[一二三四五六日天末]|"
    r"几点|几号|星期|时间|日期|早上|上午|中午|下午|晚上|今晚|"
    r"\d{1,2}\s*点|\d{1,2}\s*月|\d{1,2}\s*号)"
)

_REQUIRED = {
    "query_weather": ["city"],
    "search_poi": ["keyword"],
    "navigate_to": ["destination"],
    "set_location": ["address"],
    "remember": ["key", "value"],
    "query_flight_status": ["flight_no"],
}

_DATA_FILE = (Path(__file__).resolve().parent.parent /
              "training" / "data" / "shengxing_toolcall_v10.jsonl")
_prompt_cache: Optional[Dict[str, str]] = None
_last_warn_ts = 0.0


class _RouterStats:
    """进程内线程安全的本地路由埋点（重启清零，可经端点 reset）。

    只统计 first_tool_response 真正被调用的次数（即已启用且首轮），不统计未启用。
    hit = 本地给出合格工具并被采信；fallback = 本地返回 None 走回退老师。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.window_start = time.time()
            self.attempted = 0
            self.hits: Counter = Counter()
            self.fallbacks: Counter = Counter()
            self.latency_ms_sum = 0.0
            self.latency_count = 0
            self.last_error: Optional[str] = None

    def record_attempt(self) -> None:
        with self._lock:
            self.attempted += 1

    def record_hit(self, tool: str, latency_ms: float) -> None:
        with self._lock:
            self.hits[tool] += 1
            self.latency_ms_sum += latency_ms
            self.latency_count += 1

    def record_fallback(self, reason: str, latency_ms: float, error: Optional[str] = None) -> None:
        with self._lock:
            self.fallbacks[reason] += 1
            self.latency_ms_sum += latency_ms
            self.latency_count += 1
            if error is not None:
                self.last_error = error

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            avg = self.latency_ms_sum / self.latency_count if self.latency_count else 0.0
            hit_total = sum(self.hits.values())
            fb_total = sum(self.fallbacks.values())
            return {
                "enabled": is_enabled(),
                "window_seconds": int(time.time() - self.window_start),
                "attempted": self.attempted,
                "hit_total": hit_total,
                "fallback_total": fb_total,
                "hit_rate": round(hit_total / self.attempted * 100, 1) if self.attempted else 0.0,
                "avg_latency_ms": round(avg, 1),
                "hits_by_tool": dict(self.hits),
                "fallbacks_by_reason": dict(self.fallbacks),
                "last_error": self.last_error,
            }


_stats = _RouterStats()

# 健康状态短缓存：避免每次状态查询/路由前都真实探测 8001（5s TTL）
_HEALTH_CACHE: Dict[str, Any] = {"value": None, "ts": 0.0}
_HEALTH_LOCK = threading.Lock()
_HEALTH_TTL = 5.0
_HEALTH_TIMEOUT = 3.0


def get_stats_snapshot() -> Dict[str, Any]:
    return _stats.snapshot()


def reset_stats() -> None:
    _stats.reset()


def is_enabled() -> bool:
    return os.getenv("SHENGXING_LOCAL_ROUTER_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def _config_url() -> str:
    return os.getenv("SHENGXING_LOCAL_ROUTER_URL", "http://127.0.0.1:8001/v1").strip() or "http://127.0.0.1:8001/v1"


def sanitize_url(url: Optional[str]) -> str:
    """只保留健康检查可展示的 scheme/host/port/path，不回显凭据与 query。

    重新构造 netloc，而不是从原字符串里删除片段，避免 userinfo、query 或
    fragment 以编码/异常形式残留。无法解析或不是 HTTP(S) 时返回空字符串。
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            return ""
        host = parts.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = parts.port
        except ValueError:
            return ""
        netloc = f"{host}:{port}" if port is not None else host
        path = parts.path or ""
        return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))
    except Exception:
        return ""


def _config_model() -> str:
    return os.getenv("SHENGXING_LOCAL_ROUTER_MODEL", "gpt-3.5-turbo").strip() or "gpt-3.5-turbo"


def _probe_health() -> Dict[str, Any]:
    """真实探测 8001 是否健康：GET <url>/models，短超时。返回 {healthy, error_category}。"""
    models_url = _config_url().rstrip("/") + "/models"
    try:
        import urllib.request
        with urllib.request.urlopen(models_url, timeout=_HEALTH_TIMEOUT) as resp:  # noqa: S310
            status = getattr(resp, "status", 200)
            if status == 200:
                return {"healthy": True, "error_category": None}
            return {"healthy": False, "error_category": f"http_{status}"}
    except Exception as e:  # noqa: BLE001
        return {"healthy": False, "error_category": type(e).__name__}


def _reset_health_cache() -> None:
    with _HEALTH_LOCK:
        _HEALTH_CACHE["value"] = None
        _HEALTH_CACHE["ts"] = 0.0


def health_status() -> Dict[str, Any]:
    """本地路由健康状态（带 5s 短缓存）。未启用时 healthy=False 且不探测。

    返回 enabled / healthy / url / model / last_error_category（路由层最近失败类名）/
    probe_error_category（探测失败类名）/ checked_at / cached。
    """
    if not is_enabled():
        return {
            "enabled": False, "healthy": False,
            "url": sanitize_url(_config_url()), "model": _config_model(),
            "last_error_category": None, "probe_error_category": "disabled",
            "checked_at": None, "cached": False,
        }
    now = time.time()
    with _HEALTH_LOCK:
        cached_val = _HEALTH_CACHE["value"]
        if cached_val is not None and (now - _HEALTH_CACHE["ts"]) < _HEALTH_TTL:
            out = dict(cached_val)
            out["url"] = sanitize_url(out.get("url"))
            out["cached"] = True
            return out
    probed = _probe_health()
    snap = _stats.snapshot()
    last_err = snap.get("last_error")
    last_cat = last_err.split(":", 1)[0] if isinstance(last_err, str) and last_err else None
    result = {
        "enabled": True,
        "healthy": bool(probed["healthy"]),
        "url": sanitize_url(_config_url()),
        "model": _config_model(),
        "last_error_category": last_cat,
        "probe_error_category": probed["error_category"],
        "checked_at": now,
        "cached": False,
    }
    with _HEALTH_LOCK:
        _HEALTH_CACHE["value"] = result
        _HEALTH_CACHE["ts"] = now
    return result


def _load_prompt() -> Optional[Dict[str, str]]:
    """从 v10 数据首行取训练时完全一致的 system/tools（保证渲染前缀一致）。"""
    global _prompt_cache
    if _prompt_cache is not None:
        return _prompt_cache
    try:
        with open(_DATA_FILE, encoding="utf-8") as f:
            row = json.loads(f.readline())
        _prompt_cache = {"system": row["system"], "tools": row["tools"]}
        return _prompt_cache
    except Exception as e:
        logger.warning(f"local_router: 读取路由 prompt 失败 {_DATA_FILE}: {e}")
        return None


def _warn_throttled(msg: str) -> None:
    global _last_warn_ts
    now = time.time()
    if now - _last_warn_ts > 60:
        logger.warning(msg)
        _last_warn_ts = now


def normalize_call(name: str, raw_args: Any) -> Optional[Dict[str, Any]]:
    """把学生输出清洗成真实工具参数；不合法/缺必填返回 None（回退老师）。"""
    if name not in ALLOWED_TOOLS:
        return None
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args or "{}")
        except Exception:
            return None
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        args = {}
    if not isinstance(args, dict):
        return None

    aliases = ALIASES.get(name, {})
    allowed = SCHEMA[name]
    clean: Dict[str, Any] = {}
    for k, v in args.items():
        k2 = aliases.get(k, k)
        if k2 in allowed and v is not None:
            clean[k2] = v

    # 空字符串视为缺失
    for k in list(clean):
        if isinstance(clean[k], str) and not clean[k].strip():
            clean.pop(k)

    for req in _REQUIRED.get(name, []):
        if req not in clean or clean[req] in ("", None):
            return None

    if name == "query_flight_status":
        no = str(clean["flight_no"]).strip().upper().replace(" ", "")
        if not (2 <= len(no) <= 8 and any(ch.isdigit() for ch in no)):
            return None
        clean["flight_no"] = no
    if name == "remember":
        clean["value"] = str(clean["value"]).strip()
        clean["key"] = str(clean["key"]).strip()
        if not clean["value"] or not clean["key"]:
            return None
        cat = clean.get("category")
        if cat not in {"preference", "location", "route", "person", "other"}:
            clean.pop("category", None)
    return clean


async def first_tool_response(user_text: str) -> Optional[SimpleNamespace]:
    """调本地学生拿首轮唯一工具调用，返回与 chat() 响应同构的对象；否则 None。"""
    if not is_enabled() or not (user_text or "").strip():
        return None
    t0 = time.perf_counter()
    _stats.record_attempt()
    _ms = lambda: (time.perf_counter() - t0) * 1000.0

    # 先看健康状态（5s 缓存、探测超时很短）：8001 没起就直接让位给云端老师，
    # 不把 10s 的 LLM 超时耗在必然失败的连接上。
    try:
        if not health_status().get("healthy"):
            _stats.record_fallback("health_unhealthy", _ms())
            return None
    except Exception:  # noqa: BLE001  健康探测自身出错时按"可用"继续，宁可多试一次
        pass

    prompt = _load_prompt()
    if prompt is None:
        _stats.record_fallback("prompt_load_fail", _ms())
        return None

    base_url = os.getenv("SHENGXING_LOCAL_ROUTER_URL", "http://127.0.0.1:8001/v1")
    model = os.getenv("SHENGXING_LOCAL_ROUTER_MODEL", "gpt-3.5-turbo")
    try:
        timeout = float(os.getenv("SHENGXING_LOCAL_ROUTER_TIMEOUT", "10"))
    except ValueError:
        timeout = 10.0

    try:
        from openai import AsyncOpenAI
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        _warn_throttled(f"local_router: openai 未安装，回退老师: {e}")
        _stats.record_fallback("no_openai", _ms(), error=err)
        return None

    client = None
    try:
        client = AsyncOpenAI(base_url=base_url, api_key="local", timeout=timeout)
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt["system"]},
                {"role": "user", "content": user_text},
            ],
            tools=json.loads(prompt["tools"]),
            temperature=0.0,
            max_tokens=160,
        )
        msg = resp.choices[0].message
        tcs = msg.tool_calls or []
        if len(tcs) != 1:
            _stats.record_fallback("no_tool" if len(tcs) == 0 else "multi_tool", _ms())
            return None
        tc = tcs[0]
        name = tc.function.name
        if name == "get_current_time" and not _TIME_HINT.search(user_text):
            logger.info("local_router: gct 但句中无时间词（疑似闲聊），回退老师")
            _stats.record_fallback("gct_no_timehint", _ms())
            return None
        clean = normalize_call(name, tc.function.arguments)
        if clean is None:
            logger.info(f"local_router: {name} 参数不合格/非白名单，回退老师")
            _stats.record_fallback("bad_args", _ms())
            return None
        logger.info(f"local_router: 命中 {name} {clean}")
        _stats.record_hit(name, _ms())
        return SimpleNamespace(
            content="",
            tool_calls=[{
                "id": f"local-{uuid.uuid4().hex[:12]}",
                "type": "function",
                "name": name,
                "arguments": json.dumps(clean, ensure_ascii=False),
            }],
            usage={},
            routed_by="local_v10",
        )
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        _warn_throttled(f"local_router: 调用失败，回退老师 ({err})")
        _stats.record_fallback("error", _ms(), error=err)
        return None
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass

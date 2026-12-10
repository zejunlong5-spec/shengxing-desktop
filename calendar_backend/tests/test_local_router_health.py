"""Task 2 / AC-9, AC-10 —— 本地路由健康状态与假客户端三类路径测试。

用一个随机端口的最小 HTTP 服务器模拟 8001，覆盖：
- 关闭时不访问网络（disabled 不探测、first_tool 不发请求）
- 健康时命中并记账
- 超时/无工具/非法参数时回退老师并记录 fallback 原因
- /api/stats/local-router/health 端点返回必需字段

不碰生产 8000/8001，独立进程 + 随机端口。
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import agent.local_router as R


class _FakeState:
    chat_mode: str = "hit"          # hit | no_tool | bad_args | slow
    request_count: int = 0
    lock = threading.Lock()


def _make_chat_body(mode: str) -> str:
    if mode == "no_tool":
        return json.dumps({"id": "x", "choices": [{"message": {"role": "assistant", "content": "好的"}}], "usage": {}})
    if mode == "bad_args":
        # query_weather 但 arguments 不是合法 JSON → normalize 失败
        args = "not-json"
    else:
        args = json.dumps({"city": "北京"}, ensure_ascii=False)
    return json.dumps({
        "id": "x",
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "query_weather", "arguments": args},
                }],
            },
        }],
        "usage": {},
    }, ensure_ascii=False)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # noqa: D401
        pass

    def do_GET(self):  # noqa: N802
        with _FakeState.lock:
            _FakeState.request_count += 1
        if self.path.endswith("/models"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"data":[{"id":"gpt-3.5-turbo"}]}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):  # noqa: N802
        with _FakeState.lock:
            _FakeState.request_count += 1
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n:
            self.rfile.read(n)
        if _FakeState.chat_mode == "slow":
            time.sleep(3.0)
        body = _make_chat_body(_FakeState.chat_mode)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))


@pytest.fixture(scope="module")
def fake_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield port
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def _reset_counters():
    R.reset_stats()
    R._reset_health_cache()
    with _FakeState.lock:
        _FakeState.request_count = 0
        _FakeState.chat_mode = "hit"
    yield
    R.reset_stats()
    R._reset_health_cache()


def _set_env(monkeypatch, port: int, enabled: bool, timeout: str | None = None):
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_URL", f"http://127.0.0.1:{port}/v1")
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_MODEL", "gpt-3.5-turbo")
    if enabled:
        monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "1")
    else:
        monkeypatch.delenv("SHENGXING_LOCAL_ROUTER_ENABLED", raising=False)
    if timeout is not None:
        monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_TIMEOUT", timeout)


# ---- TR-2.4: 健康状态端点 ----

def test_health_disabled_does_not_probe(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=False)
    with _FakeState.lock:
        before = _FakeState.request_count
    h = R.health_status()
    with _FakeState.lock:
        after = _FakeState.request_count
    assert h["enabled"] is False
    assert h["healthy"] is False
    assert h["probe_error_category"] == "disabled"
    assert after == before  # 关闭时不发任何探测请求


def test_health_enabled_live_and_cached(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True)
    h1 = R.health_status()
    assert h1["enabled"] is True
    assert h1["healthy"] is True
    assert h1["probe_error_category"] is None
    assert h1["cached"] is False
    h2 = R.health_status()  # 5s 内命中缓存
    assert h2["cached"] is True
    assert h2["healthy"] is True


def test_health_unhealthy_when_port_wrong(monkeypatch):
    # 指向一个几乎肯定没人监听的端口
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "1")
    h = R.health_status()
    assert h["enabled"] is True
    assert h["healthy"] is False
    assert h["probe_error_category"]  # 非空（连接错误类名）


def test_health_endpoint_fields(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True)
    from routes.stats import local_router_health
    r = local_router_health(refresh=1)
    assert r["status"] == "success"
    d = r["data"]
    for key in ("enabled", "healthy", "url", "model", "last_error_category",
                "probe_error_category", "checked_at", "cached"):
        assert key in d
    assert d["url"].startswith("http://127.0.0.1:")
    assert d["model"] == "gpt-3.5-turbo"


# ---- TR-2.3: 假 OpenAI 客户端三类路径 ----

def test_router_disabled_no_request(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=False)
    with _FakeState.lock:
        before = _FakeState.request_count
    resp = asyncio.run(R.first_tool_response("北京天气怎么样"))
    with _FakeState.lock:
        after = _FakeState.request_count
    assert resp is None
    assert after == before  # 关闭时不访问学生服务
    snap = R.get_stats_snapshot()
    assert snap["attempted"] == 0


def test_router_hit_records_stat(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True)
    _FakeState.chat_mode = "hit"
    resp = asyncio.run(R.first_tool_response("北京天气怎么样"))
    assert resp is not None
    assert resp.tool_calls[0]["name"] == "query_weather"
    assert getattr(resp, "routed_by", None) == "local_v10"
    snap = R.get_stats_snapshot()
    assert snap["attempted"] == 1
    assert snap["hit_total"] == 1
    assert snap["fallback_total"] == 0
    assert snap["hits_by_tool"].get("query_weather") == 1


def test_router_fallback_no_tool(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True)
    _FakeState.chat_mode = "no_tool"
    resp = asyncio.run(R.first_tool_response("你好"))
    assert resp is None
    snap = R.get_stats_snapshot()
    assert snap["attempted"] == 1
    assert snap["hit_total"] == 0
    assert snap["fallbacks_by_reason"].get("no_tool") == 1


def test_router_fallback_bad_args(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True)
    _FakeState.chat_mode = "bad_args"
    resp = asyncio.run(R.first_tool_response("北京天气怎么样"))
    assert resp is None
    snap = R.get_stats_snapshot()
    assert snap["attempted"] == 1
    assert snap["fallbacks_by_reason"].get("bad_args") == 1


def test_router_fallback_timeout(monkeypatch, fake_server):
    _set_env(monkeypatch, fake_server, enabled=True, timeout="1")
    _FakeState.chat_mode = "slow"  # 服务端 sleep 3s > 1s 超时
    resp = asyncio.run(R.first_tool_response("北京天气怎么样"))
    assert resp is None
    snap = R.get_stats_snapshot()
    assert snap["attempted"] == 1
    assert snap["fallbacks_by_reason"].get("error") == 1

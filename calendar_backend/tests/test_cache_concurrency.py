"""缓存层并发安全测试。

覆盖本次预防性加固的三处缓存：
- routes.flights：_FLIGHT_CACHE / _STATUS_CACHE 的 get/set（含容量清理遍历）
- agent.llm：_clients 的 check-then-act 单飞（并发首次访问只建一个客户端）
cloud_asr token 缓存因刷新依赖阿里云外网，不在线上测试中触发，其锁逻辑与
llm 单飞同构（双检锁），由代码审查保障。

不依赖外部服务：llm 构建函数被 mock。用 threading.Barrier 制造真并发。
"""
import threading

import pytest

from routes import flights
from agent import llm


def test_flights_cache_concurrent_read_write():
    """并发 set/get：不抛异常，读到的值要么是 None 要么等于写入值。"""
    flights._FLIGHT_CACHE.clear()
    flights._STATUS_CACHE.clear()
    n = 30
    barrier = threading.Barrier(n)
    errors: list = []

    def worker(i: int):
        try:
            barrier.wait()
            for j in range(40):
                key = f"k{i}-{j}"
                flights._cache_set(key, {"v": j})
                flights._status_cache_set(key, {"v": j})
                got = flights._cache_get(key)
                assert got is None or got == {"v": j}
                got2 = flights._status_cache_get(key)
                assert got2 is None or got2 == {"v": j}
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"flights 缓存并发异常: {errors[:3]}"


def test_flights_cache_capacity_cleanup_concurrent():
    """容量清理（sorted 遍历 + pop）与写入并发：不抛 RuntimeError，且容量受控。"""
    flights._FLIGHT_CACHE.clear()
    for i in range(480):
        flights._cache_set(f"pre{i}", i)
    n = 20
    barrier = threading.Barrier(n)
    errors: list = []

    def worker(i: int):
        try:
            barrier.wait()
            for j in range(30):
                flights._cache_set(f"w{i}-{j}", j)
                flights._cache_get(f"w{i}-{j}")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"flights 容量清理并发异常: {errors[:3]}"
    assert len(flights._FLIGHT_CACHE) <= 500


def test_llm_clients_single_flight():
    """并发首次访问同一 provider：_build_client 只调用一次（锁实现单飞）。"""
    if not hasattr(llm, "_build_client"):
        pytest.skip("当前 llm 版本无 _build_client（未重构），跳过单飞计数测试")
    llm._clients.clear()
    calls = {"n": 0}
    orig_build = llm._build_client

    def fake_build(provider):
        calls["n"] += 1
        return object()

    llm._build_client = fake_build
    try:

        class _P:
            base_url = "http://single-flight-test"
            api_key = "k-test"

        provider = _P()
        n = 25
        barrier = threading.Barrier(n)
        errors: list = []

        def worker():
            try:
                barrier.wait()
                llm._get_client(provider)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors, f"llm 客户端并发异常: {errors[:3]}"
        assert calls["n"] == 1, (
            f"_build_client 被调用 {calls['n']} 次，期望 1 次——单飞（锁）失效"
        )
        assert len(llm._clients) == 1
    finally:
        llm._build_client = orig_build
        llm._clients.clear()

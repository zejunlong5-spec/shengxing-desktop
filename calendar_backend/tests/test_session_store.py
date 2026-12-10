"""session_store 并发锁与基本行为测试。

验证点：
- 基本读写语义（set / get / pin 优先 / is_pinned / clear）
- 空 session_id 守卫不写入
- 多线程并发写同一 session 不抛异常、最终值字段完整（无半写）
- 并发 clear 与 get/is_pinned 交错不崩溃（锁保证两步 pop 原子）
（用例间隔离由 conftest._isolated_state 保障：每个用例前清 _LOCATIONS/_PINNED）
"""
import threading

from agent import session_store as ss


def test_set_get_location():
    ss.set_session_location("loc1", 30.1, 120.2, "杭州市")
    loc = ss.get_session_location("loc1")
    assert loc is not None
    assert loc["lat"] == 30.1 and loc["lon"] == 120.2
    assert loc["address"] == "杭州市"


def test_pin_overrides_location_and_flag():
    ss.set_session_location("p1", 30.0, 120.0, "杭州")
    ss.pin_session_location("p1", 30.5, 120.5, "西湖", "杭州")
    loc = ss.get_session_location("p1")
    assert loc is not None and loc["pinned"] is True
    assert loc["lat"] == 30.5 and loc["city"] == "杭州"
    assert ss.is_location_pinned("p1") is True


def test_get_falls_back_to_location_when_unpinned():
    ss.set_session_location("p2", 30.0, 120.0, "杭州")
    assert ss.is_location_pinned("p2") is False
    loc = ss.get_session_location("p2")
    assert loc is not None and "pinned" not in loc


def test_clear_session_removes_both():
    ss.set_session_location("c1", 1, 2, "x")
    ss.pin_session_location("c1", 3, 4, "y", "z")
    ss.clear_session("c1")
    assert ss.get_session_location("c1") is None
    assert ss.is_location_pinned("c1") is False


def test_empty_session_id_is_noop():
    ss.set_session_location("", 1, 2, "x")
    ss.pin_session_location("", 1, 2)
    assert ss.get_session_location("") is None
    assert ss.is_location_pinned("") is False
    assert ss.get_session_location(None) is None  # type: ignore[arg-type]


def test_concurrent_writes_same_session_no_corruption():
    """多线程并发写同一 session：不抛异常，最终值字段完整（无半写）。"""
    sid = "concurrent_w"
    n_threads = 40
    n_iters = 25
    barrier = threading.Barrier(n_threads)
    errors: list = []

    def worker(i: int):
        try:
            barrier.wait()
            for _ in range(n_iters):
                ss.set_session_location(sid, float(i), float(i), f"addr{i}")
                loc = ss.get_session_location(sid)
                assert loc is not None
                assert {"lat", "lon", "address"} <= set(loc.keys())
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"并发写异常: {errors[:3]}"
    final = ss.get_session_location(sid)
    assert final is not None
    assert set(final.keys()) == {"lat", "lon", "address"}


def test_concurrent_clear_vs_read_no_crash():
    """并发 clear 与 get/is_pinned 交错：不抛异常（锁保护两步 pop 原子性）。"""
    sid = "concurrent_c"
    ss.set_session_location(sid, 1, 2, "x")
    n_threads = 30
    barrier = threading.Barrier(n_threads)
    errors: list = []

    def worker():
        try:
            barrier.wait()
            for _ in range(40):
                ss.clear_session(sid)
                ss.get_session_location(sid)
                ss.is_location_pinned(sid)
                ss.set_session_location(sid, 1, 2, "x")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"并发清读异常: {errors[:3]}"

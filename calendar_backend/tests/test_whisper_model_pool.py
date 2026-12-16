"""whisper 固定槽位模型池：独占、并发、超时与异常归还。"""
import queue
import threading
import time

import pytest

import whisper_asr as wa


@pytest.fixture
def pool(monkeypatch):
    size = 2
    monkeypatch.setattr(wa, "_POOL_SIZE", size)
    monkeypatch.setattr(wa, "_POOL_MODELS", [object() for _ in range(size)])
    monkeypatch.setattr(wa, "_POOL_LOCKS", [threading.Lock() for _ in range(size)])
    free = queue.Queue()
    for i in range(size):
        free.put(i)
    monkeypatch.setattr(wa, "_POOL_FREE_SLOTS", free)
    monkeypatch.setattr(wa, "WHISPER_POOL_ACQUIRE_TIMEOUT", 0.2)
    return free


def test_pool_hands_out_distinct_slots_and_reuses_after_release(pool):
    seen = []
    with wa._borrow_model() as a:
        with wa._borrow_model() as b:
            assert a is not b
            seen.extend([a, b])
    assert pool.qsize() == 2
    with wa._borrow_model() as c:
        assert c in seen


def test_pool_timeout_when_all_slots_held(pool):
    with wa._borrow_model():
        with wa._borrow_model():
            t0 = time.perf_counter()
            with pytest.raises(TimeoutError, match="模型池忙"):
                with wa._borrow_model():
                    pass
            assert time.perf_counter() - t0 >= 0.15


def test_slot_returned_when_decode_raises(pool):
    with pytest.raises(RuntimeError, match="decode boom"):
        with wa._borrow_model():
            raise RuntimeError("decode boom")
    assert pool.qsize() == 2
    with wa._borrow_model() as m:
        assert m is not None


def test_pool_serializes_same_slot_but_allows_two_parallel(pool):
    active = 0
    max_active = 0
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker():
        nonlocal active, max_active
        with wa._borrow_model():
            with lock:
                active += 1
                max_active = max(max_active, active)
            barrier.wait(timeout=2)
            time.sleep(0.05)
            with lock:
                active -= 1

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=3)
    assert max_active == 2
    assert pool.qsize() == 2


def test_status_reports_loaded_slots(pool):
    st = wa.get_model_pool_status()
    assert st["size"] == 2
    assert st["loaded"] == 2

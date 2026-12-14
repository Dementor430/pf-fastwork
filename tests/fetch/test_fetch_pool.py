import threading

import pytest

from pf_fastwork.fetch.pool import BufferPool, PoolClosed, PooledSpan


def test_pool_hands_out_no_more_buffers_than_its_capacity():
    pool = BufferPool(buffer_size=8, capacity=2)
    first, second = pool.try_acquire(), pool.try_acquire()
    assert len(first) == len(second) == 8 and first is not second
    assert pool.try_acquire() is None
    assert pool.alive == 2


def test_released_buffer_is_handed_out_again_instead_of_a_new_one():
    pool = BufferPool(buffer_size=8, capacity=2)
    first = pool.try_acquire()
    pool.release(first)
    assert pool.try_acquire() is first
    assert pool.alive == 1


def test_release_notifies_the_listener():
    notified = []
    pool = BufferPool(buffer_size=8, capacity=1, on_release=lambda: notified.append(True))
    pool.release(pool.try_acquire())
    assert notified == [True]


def test_closed_pool_refuses_to_hand_out_buffers():
    pool = BufferPool(buffer_size=8, capacity=1)
    pool.close()
    with pytest.raises(PoolClosed):
        pool.try_acquire()


def test_span_exposes_exactly_its_bytes_at_its_offset():
    pool = BufferPool(buffer_size=8, capacity=1)
    buffer = pool.try_acquire()
    buffer[:3] = b"abc"
    span = PooledSpan(40, buffer, 3, pool)
    assert span.offset == 40 and bytes(span.data) == b"abc" and not span.data.readonly


def test_span_release_returns_the_buffer_once():
    pool = BufferPool(buffer_size=8, capacity=1)
    span = PooledSpan(0, pool.try_acquire(), 8, pool)
    span.release()
    span.release()
    assert pool.alive == 0
    assert pool.try_acquire() is not None and pool.try_acquire() is None


def test_span_data_is_unusable_after_release():
    pool = BufferPool(buffer_size=8, capacity=1)
    span = PooledSpan(0, pool.try_acquire(), 8, pool)
    data = span.data
    span.release()
    with pytest.raises(ValueError):
        data[0]


def test_span_releases_itself_as_a_context_manager():
    pool = BufferPool(buffer_size=8, capacity=1)
    with PooledSpan(0, pool.try_acquire(), 8, pool):
        assert pool.alive == 1
    assert pool.alive == 0


def test_pool_is_safe_under_concurrent_acquire_and_release():
    pool = BufferPool(buffer_size=8, capacity=3)
    most = []

    def churn():
        for _ in range(2000):
            buffer = pool.try_acquire()
            if buffer is not None:
                most.append(pool.alive)
                pool.release(buffer)

    threads = [threading.Thread(target=churn) for _ in range(8)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert pool.alive == 0 and max(most) <= 3

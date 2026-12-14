import gc
import hashlib
import io
import os
import threading
import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pirateface.seed import hybrid
from pirateface.work.resumable_hash import ResumableSHA256 as Stock

from pf_fastwork import DEFAULT_WINDOW, FileHasher, HashingPool, ResumableSha256, sha256_backend, sha256_backends

BLOCK = hybrid.BLOCK
PIECE = 262_144
MESSAGE = hashlib.shake_256(b"file hasher").digest(5 * PIECE + 3 * BLOCK + 77)
MIB = 1 << 20
THREAD_NAME_PREFIX = "pf-hash"


def hashing_threads():
    names = [(task / "comm").read_text().strip() for task in Path("/proc/self/task").iterdir()]
    return sorted(name for name in names if name.startswith(THREAD_NAME_PREFIX))


@pytest.fixture
def pool():
    with HashingPool(3) as pool:
        yield pool


def stock_hashes(data, piece_length, padded):
    per_piece = hybrid.blocks_per_piece(piece_length)
    piece_pad = hybrid._merkle([hybrid.ZERO] * per_piece, hybrid.ZERO)
    size, root, layer, v1, sha256, block_file = hybrid._hash_file_parallel(
        lambda: io.BytesIO(data),
        per_piece=per_piece,
        plen=piece_length,
        piece_pad=piece_pad,
        padded=padded,
        keep_sums=True,
        keep_blocks=True,
        stop=threading.Event(),
    )
    with block_file:
        block_file.seek(0)
        return size, root, layer, v1, sha256, block_file.read()


def split(joined, width=32):
    return [joined[start : start + width] for start in range(0, len(joined), width)]


def as_stock(finished, piece_length, leaves):
    per_piece = hybrid.blocks_per_piece(piece_length)
    piece_pad = hybrid._merkle([hybrid.ZERO] * per_piece, hybrid.ZERO)
    root, layer = hybrid._file_v2(
        finished.size, split(finished.tail_leaves), split(finished.roots), per_piece, piece_length, piece_pad
    )
    return finished.size, root, layer, finished.v1, finished.sha256, leaves


def cut(data, bounds):
    view = memoryview(data)
    return [view[start:end] for start, end in zip(bounds, bounds[1:])]


@pytest.mark.parametrize("backend", sha256_backends())
@pytest.mark.parametrize("padded", [False, True])
@pytest.mark.parametrize("span", [1 << 30, PIECE, PIECE + 1, PIECE + BLOCK, PIECE // 2, 3 * BLOCK + 7])
def test_equals_stock_for_every_span_size(backend, padded, span):
    with HashingPool(2, backend=backend) as pool, FileHasher(pool, PIECE, pad_last_piece=padded) as hasher:
        leaves = b""
        for start in range(0, len(MESSAGE), span):
            hasher.add(MESSAGE[start : start + span])
            leaves += hasher.take_committed().leaves
        finished = hasher.finish()
    assert as_stock(finished, PIECE, leaves + finished.leaves) == stock_hashes(MESSAGE, PIECE, padded)


@settings(max_examples=60, deadline=None)
@given(
    size=st.integers(min_value=0, max_value=len(MESSAGE)),
    cuts=st.lists(st.integers(min_value=0, max_value=len(MESSAGE)), max_size=12),
    piece_length=st.sampled_from([2 * BLOCK, PIECE, 2 * PIECE]),
    padded=st.booleans(),
    workers=st.sampled_from([1, 2, 5]),
)
def test_equals_stock_over_random_sizes_and_split_points(size, cuts, piece_length, padded, workers):
    data = MESSAGE[:size]
    bounds = [0, *sorted(min(point, size) for point in cuts), size]
    with HashingPool(workers) as pool, FileHasher(pool, piece_length, pad_last_piece=padded, window=2) as hasher:
        leaves = b""
        for span in cut(data, bounds):
            hasher.add(span)
            leaves += hasher.take_committed().leaves
        finished = hasher.finish()
    assert as_stock(finished, piece_length, leaves + finished.leaves) == stock_hashes(data, piece_length, padded)


def test_pool_defaults_and_attributes():
    with HashingPool() as default, HashingPool(7, backend="rust-crypto") as chosen:
        assert default.workers == min(os.cpu_count(), 4)
        assert default.backend == sha256_backend()
        assert (chosen.workers, chosen.backend) == (7, "rust-crypto")
    with pytest.raises(ValueError, match="unknown SHA-256 backend 'openssl'"):
        HashingPool(backend="openssl")
    with pytest.raises(ValueError, match="at least one worker"):
        HashingPool(0)


def test_pool_runs_two_lanes_and_its_workers_and_leaves_no_thread_behind():
    assert hashing_threads() == []
    pool = HashingPool(3)
    assert hashing_threads() == ["pf-hash-0", "pf-hash-1", "pf-hash-2", "pf-hash-v1", "pf-hash-whole"]
    pool.close()
    pool.close()
    assert hashing_threads() == []


def test_layout_is_validated(pool):
    assert FileHasher(pool, PIECE, pad_last_piece=True).window == DEFAULT_WINDOW
    with pytest.raises(ValueError, match="positive multiple of 16384"):
        FileHasher(pool, PIECE + 1, pad_last_piece=True)
    with pytest.raises(ValueError, match="at least one span"):
        FileHasher(pool, PIECE, pad_last_piece=True, window=0)
    with pytest.raises(TypeError):
        FileHasher(pool, PIECE)


def test_a_bytearray_cannot_be_resized_until_the_hasher_let_go_of_it(pool):
    span = bytearray(MESSAGE[: 2 * PIECE])
    released = []
    with FileHasher(pool, PIECE, pad_last_piece=True) as hasher:
        hasher.add(span, lambda: released.append(threading.get_ident()))
        if not released:
            with pytest.raises(BufferError):
                span.append(1)
        hasher.finish()
        assert released == [threading.get_ident()]
        span.append(1)


def test_a_span_cannot_be_recycled_while_workers_still_read_it(pool):
    backing = bytearray(48 * MIB)
    view = memoryview(backing)
    released = []

    def release():
        view.release()
        released.append(True)

    with FileHasher(pool, PIECE, pad_last_piece=True) as hasher:
        hasher.add(view, release)
        assert hasher.spans_in_flight == 1
        with pytest.raises(BufferError):
            view.release()
        with pytest.raises(BufferError):
            backing.extend(b"x")
        assert not released
        finished = hasher.finish()
        assert released == [True]
        assert hasher.spans_in_flight == 0
    assert finished.sha256 == hashlib.sha256(bytes(48 * MIB)).hexdigest()
    backing.extend(b"x")


def test_release_runs_once_per_span_in_order_only_after_its_export_is_gone(pool):
    spans = [bytearray(MESSAGE[start : start + PIECE + 5]) for start in range(0, len(MESSAGE), PIECE + 5)]
    order = []

    def releasing(index):
        def release():
            spans[index].append(0)
            spans[index].pop()
            order.append(index)

        return release

    with FileHasher(pool, PIECE, pad_last_piece=True, window=2) as hasher:
        for index, span in enumerate(spans):
            hasher.add(span, releasing(index))
        hasher.finish()
    assert sorted(order) == list(range(len(spans)))


def test_add_waits_so_that_no_more_spans_than_the_window_are_in_flight():
    window, added, released, most = 2, 0, [], 0
    spans = [bytearray(os.urandom(4 * MIB)) for _ in range(3)]
    with HashingPool(1) as pool, FileHasher(pool, PIECE, pad_last_piece=True, window=window) as hasher:
        for _ in range(24):
            hasher.add(memoryview(spans[added % 3]), lambda: released.append(True))
            added += 1
            most = max(most, added - len(released))
            assert hasher.spans_in_flight <= window
        hasher.finish()
    assert len(released) == 24
    assert most <= window


class Ticker:
    LEAST_TICKS_PER_SECOND = 100

    def __init__(self):
        self.ticks, self._stop = 0, threading.Event()
        self._thread = threading.Thread(target=self._tick)

    def _tick(self):
        while not self._stop.wait(0.001):
            self.ticks += 1

    def __enter__(self):
        self._thread.start()
        self._started, self._ticks_before = time.perf_counter(), self.ticks
        return self

    def __exit__(self, *exc):
        self.elapsed = time.perf_counter() - self._started
        self.ticks_per_second = (self.ticks - self._ticks_before) / self.elapsed
        self._stop.set()
        self._thread.join()


def test_the_interpreter_keeps_running_while_add_waits_for_room():
    span = bytearray(os.urandom(16 * MIB))
    with HashingPool(1) as pool, FileHasher(pool, PIECE, pad_last_piece=True, window=1) as hasher:
        with Ticker() as ticker:
            for _ in range(12):
                hasher.add(span)
        hasher.finish()
    assert ticker.elapsed > 0.1
    assert ticker.ticks_per_second > Ticker.LEAST_TICKS_PER_SECOND


def test_the_interpreter_keeps_running_while_finish_waits_for_the_workers():
    span = bytearray(os.urandom(16 * MIB))
    with HashingPool(1) as pool, FileHasher(pool, PIECE, pad_last_piece=True, window=12) as hasher:
        for _ in range(12):
            hasher.add(span)
        with Ticker() as ticker:
            hasher.finish()
    assert ticker.elapsed > 0.1
    assert ticker.ticks_per_second > Ticker.LEAST_TICKS_PER_SECOND


def test_the_interpreter_keeps_running_while_close_waits_for_the_workers():
    span = bytearray(os.urandom(64 * MIB))
    with HashingPool(1) as pool:
        ticks = []
        for _ in range(20):
            hasher = FileHasher(pool, PIECE, pad_last_piece=True, window=4)
            for _ in range(4):
                hasher.add(span)
            with Ticker() as ticker:
                hasher.close()
            ticks.append((ticker.elapsed, ticker.ticks_per_second))
    waited = [rate for elapsed, rate in ticks if elapsed > 0.02]
    assert all(rate > Ticker.LEAST_TICKS_PER_SECOND for rate in waited)


def test_committed_progress_resumes_to_the_same_result_and_its_state_is_stock_compatible(pool):
    whole = stock_hashes(MESSAGE, PIECE, True)
    with FileHasher(pool, PIECE, pad_last_piece=True) as first:
        first.add(MESSAGE[: 3 * PIECE + 100])
        while (committed := first.take_committed()).offset == 0:
            time.sleep(0.001)
        v1, roots, leaves = committed.v1, committed.roots, committed.leaves
        while committed.offset < 3 * PIECE:
            time.sleep(0.001)
            committed = first.take_committed()
            v1, roots, leaves = v1 + committed.v1, roots + committed.roots, leaves + committed.leaves
    offset = committed.offset
    assert offset == 3 * PIECE
    assert (len(v1), len(roots), len(leaves)) == (3 * 20, 3 * 32, 3 * 16 * 32)
    expected_state = ResumableSha256()
    expected_state.update(MESSAGE[:offset])
    assert committed.sha256_state == expected_state.state()
    stock = Stock.restore(committed.sha256_state, offset)
    stock.update(MESSAGE[offset:])
    assert stock.hexdigest() == whole[4]

    resumed = FileHasher.resume(
        pool, PIECE, pad_last_piece=True, offset=offset, sha256_state=committed.sha256_state, v1=v1, roots=bytearray(roots)
    )
    with resumed:
        assert resumed.size == offset
        resumed.add(MESSAGE[offset:])
        finished = resumed.finish()
    assert as_stock(finished, PIECE, leaves + finished.leaves) == whole


def test_resume_refuses_what_stock_checkpoints_cannot_be(pool):
    state = ResumableSha256()
    state.update(MESSAGE[:PIECE])
    good = dict(pad_last_piece=True, offset=PIECE, sha256_state=state.state(), v1=bytes(20), roots=bytes(32))
    FileHasher.resume(pool, PIECE, **good).close()
    with pytest.raises(ValueError, match="multiple of the piece length"):
        FileHasher.resume(pool, PIECE, **{**good, "offset": PIECE + BLOCK})
    with pytest.raises(ValueError, match="one v1 hash and one v2 root per piece"):
        FileHasher.resume(pool, PIECE, **{**good, "v1": bytes(40)})
    with pytest.raises(ValueError, match="one v1 hash and one v2 root per piece"):
        FileHasher.resume(pool, PIECE, **{**good, "roots": b""})
    with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
        FileHasher.resume(pool, PIECE, **{**good, "sha256_state": ResumableSha256().state()})
    with pytest.raises(ValueError, match="^invalid SHA-256 checkpoint$"):
        FileHasher.resume(pool, PIECE, **{**good, "sha256_state": bytes(39)})


def test_leaves_are_not_returned_when_they_are_not_kept(pool):
    with FileHasher(pool, PIECE, pad_last_piece=True, keep_leaves=False) as hasher:
        hasher.add(MESSAGE)
        finished = hasher.finish()
    expected = stock_hashes(MESSAGE, PIECE, True)
    assert finished.leaves == b""
    assert as_stock(finished, PIECE, expected[5]) == expected


def test_a_finished_hasher_refuses_more_work(pool):
    with FileHasher(pool, PIECE, pad_last_piece=True) as hasher:
        hasher.add(b"abc")
        hasher.finish()
        released = []
        for attempt in (lambda: hasher.add(b"more", lambda: released.append(True)), hasher.finish):
            with pytest.raises(RuntimeError, match="already finished"):
                attempt()
    assert not released


def test_close_releases_every_span_and_later_calls_raise(pool):
    spans = [bytearray(os.urandom(8 * MIB)) for _ in range(6)]
    released = []
    hasher = FileHasher(pool, PIECE, pad_last_piece=True, window=len(spans))
    for index, span in enumerate(spans):
        hasher.add(span, lambda index=index: released.append(index))
    hasher.close()
    assert sorted(released) == list(range(len(spans)))
    assert hasher.spans_in_flight == 0
    for span in spans:
        span.append(1)
    kept = bytearray(b"kept")
    for attempt in (lambda: hasher.add(kept, lambda: released.append("late")), hasher.finish, hasher.take_committed):
        with pytest.raises(RuntimeError, match="the file hasher is closed"):
            attempt()
    kept.append(1)
    hasher.close()
    assert "late" not in released


def test_close_stops_the_workers_instead_of_hashing_what_is_queued():
    spans = [bytearray(os.urandom(16 * MIB)) for _ in range(24)]
    with HashingPool(1) as pool:
        with FileHasher(pool, PIECE, pad_last_piece=True, window=len(spans)) as hasher:
            started = time.perf_counter()
            for span in spans:
                hasher.add(span)
            hasher.finish()
            hashing_everything = time.perf_counter() - started
        hasher = FileHasher(pool, PIECE, pad_last_piece=True, window=len(spans))
        for span in spans:
            hasher.add(span)
        started = time.perf_counter()
        hasher.close()
        assert time.perf_counter() - started < hashing_everything / 4


def test_a_buffer_the_hasher_cannot_export_stays_with_the_caller(pool):
    released = []
    with FileHasher(pool, PIECE, pad_last_piece=True) as hasher:
        with pytest.raises(TypeError):
            hasher.add("text", lambda: released.append(True))
        with pytest.raises(BufferError):
            hasher.add(memoryview(bytes(64))[::2], lambda: released.append(True))
        hasher.add(b"abc")
        assert hasher.finish().sha256 == hashlib.sha256(b"abc").hexdigest()
    assert not released


def test_a_closed_pool_fails_the_hasher_and_the_span_stays_with_the_caller():
    pool = HashingPool(1)
    hasher = FileHasher(pool, PIECE, pad_last_piece=True)
    pool.close()
    span, released = bytearray(MESSAGE[:PIECE]), []
    with pytest.raises(RuntimeError, match="the hashing pool is closed"):
        hasher.add(span, lambda: released.append(True))
    hasher.close()
    span.append(1)
    assert not released


def test_an_error_in_one_release_callback_surfaces_and_the_other_spans_are_still_released(pool):
    released = []

    def failing():
        raise OSError("release failed")

    hasher = FileHasher(pool, PIECE, pad_last_piece=True)
    first, second = bytearray(MESSAGE[:PIECE]), bytearray(MESSAGE[:PIECE])
    hasher.add(first, failing)
    hasher.add(second, lambda: released.append(True))
    with pytest.raises(OSError, match="release failed"):
        hasher.close()
    assert released == [True]
    first.append(1)
    second.append(1)


def test_a_hasher_dropped_without_close_lets_go_of_its_spans(pool):
    span, released = bytearray(os.urandom(8 * MIB)), []
    hasher = FileHasher(pool, PIECE, pad_last_piece=True)
    hasher.add(span, lambda: released.append(True))
    del hasher
    gc.collect()
    assert released == [True]
    span.append(1)


def test_one_pool_hashes_many_files_one_after_another(pool):
    for size in (0, 1, BLOCK, PIECE, PIECE + 1, len(MESSAGE)):
        with FileHasher(pool, PIECE, pad_last_piece=True) as hasher:
            hasher.add(MESSAGE[:size])
            finished = hasher.finish()
        expected = stock_hashes(MESSAGE[:size], PIECE, True)
        assert as_stock(finished, PIECE, finished.leaves) == expected


def test_readonly_and_ctypes_buffers_are_hashed_in_place(pool):
    import ctypes

    array = (ctypes.c_ubyte * 1000).from_buffer_copy(MESSAGE[:1000])
    with FileHasher(pool, PIECE, pad_last_piece=False) as hasher:
        hasher.add(array)
        hasher.add(memoryview(MESSAGE)[1000:5000])
        hasher.add(b"")
        assert hasher.finish().sha256 == hashlib.sha256(MESSAGE[:5000]).hexdigest()

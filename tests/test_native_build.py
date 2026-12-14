import contextlib
import hashlib
import io
from pathlib import Path

import pytest
from pirateface.seed import hybrid, proofs

import pf_fastwork.build
from builders import sidecar

BLOCK = hybrid.BLOCK
PIECE = 262_144
TRACKERS = ["http://tracker.invalid/announce"]
CONTENTS = {
    "big.bin": hashlib.shake_256(b"big").digest(4 * PIECE + BLOCK + 9),
    "empty.bin": b"",
    "small.txt": b"small",
}
FILES = [{"path": path, "size": len(data)} for path, data in CONTENTS.items()]


def hashing_threads():
    names = [(task / "comm").read_text().strip() for task in Path("/proc/self/task").iterdir()]
    return [name for name in names if name.startswith("pf-hash")]


class RecyclableSpan:
    def __init__(self, data, ledger):
        self._backing = bytearray(data)
        self.data = memoryview(self._backing)
        self._ledger = ledger
        ledger.append(self)
        self.releases = 0

    def release(self):
        self.data.release()
        self._backing.clear()
        self.releases += 1


class InMemorySource:
    def __init__(self, span, fail_after=None, failure=OSError("the source broke")):
        self.span, self.fail_after, self.failure = span, fail_after, failure
        self.spans, self.opened, self.closed = [], [], []

    @contextlib.contextmanager
    def __call__(self, file):
        self.opened.append(file["path"])
        try:
            yield self._spans(CONTENTS[file["path"]])
        finally:
            self.closed.append(file["path"])

    def _spans(self, data):
        for start in range(0, len(data), self.span):
            if self.fail_after is not None and len(self.spans) >= self.fail_after:
                raise self.failure
            yield RecyclableSpan(data[start : start + self.span], self.spans)


def stock():
    sources = [(path.split("/"), lambda data=CONTENTS[path]: io.BytesIO(data)) for path in sorted(CONTENTS)]
    sums = {}
    with proofs.BlockHashes() as blocks:
        torrent, v1, v2 = hybrid.build_from("model", sources, TRACKERS, PIECE, sums, blocks)
        return torrent, v1, v2, sums, sidecar(blocks)


def native(source, **options):
    with proofs.BlockHashes() as blocks:
        result = pf_fastwork.build.build("org/model", "rev0", FILES, TRACKERS, PIECE, blocks, open_spans=source, **options)
        return *result, sidecar(blocks)


@pytest.mark.parametrize("span", [PIECE + 1, 3 * BLOCK + 7, 1 << 30])
def test_build_equals_stock_and_releases_each_span_exactly_once(span):
    source = InMemorySource(span)
    assert native(source, workers=2, window=2) == stock()
    assert source.spans and all(fetched.releases == 1 for fetched in source.spans)
    assert source.opened == source.closed == ["big.bin", "small.txt"]
    assert not hashing_threads()


def test_build_without_a_sidecar_equals_stock():
    result = pf_fastwork.build.build("org/model", "rev0", FILES, TRACKERS, PIECE, open_spans=InMemorySource(PIECE))
    assert result == stock()[:4]


def test_committed_progress_is_reported_per_file_with_the_sidecar_already_holding_its_leaves():
    seen = []
    with proofs.BlockHashes() as blocks:

        def on_committed(path, committed):
            seen.append((path, committed.offset, len(committed.v1), len(committed.roots), blocks._count))

        pf_fastwork.build.build(
            "org/model", "rev0", FILES, TRACKERS, PIECE, blocks,
            open_spans=InMemorySource(PIECE), on_committed=on_committed, workers=1, window=1,
        )
    assert seen
    assert {path for path, *_ in seen} == {"big.bin"}
    offsets = [offset for _, offset, *_ in seen]
    assert offsets == sorted(set(offsets)) and offsets[-1] <= 4 * PIECE
    for _, offset, v1_bytes, root_bytes, blocks_kept in seen:
        assert offset % PIECE == 0 and v1_bytes % 20 == 0 and v1_bytes // 20 == root_bytes // 32
        assert blocks_kept >= offset // BLOCK
    assert sum(v1_bytes for _, _, v1_bytes, *_ in seen) // 20 == offsets[-1] // PIECE


@pytest.mark.parametrize("failure", [OSError("the source broke"), KeyboardInterrupt()], ids=["error", "interrupt"])
@pytest.mark.parametrize("fail_after", [0, 1, 3])
def test_a_failing_source_releases_every_span_and_leaves_no_thread_behind(failure, fail_after):
    source = InMemorySource(PIECE + BLOCK, fail_after=fail_after, failure=failure)
    with pytest.raises(type(failure)):
        native(source, workers=3, window=2)
    assert len(source.spans) == fail_after
    assert all(fetched.releases == 1 for fetched in source.spans)
    assert source.closed == ["big.bin"]
    assert not hashing_threads()


def test_a_failing_progress_callback_releases_every_span_and_leaves_no_thread_behind():
    source = InMemorySource(PIECE)

    def on_committed(path, committed):
        raise RuntimeError("checkpoint failed")

    with pytest.raises(RuntimeError, match="checkpoint failed"):
        native(source, on_committed=on_committed)
    assert source.spans and all(fetched.releases == 1 for fetched in source.spans)
    assert not hashing_threads()


def test_a_span_the_hasher_refuses_is_released_by_the_build():
    class Unexportable:
        def __init__(self):
            self.data, self.releases = "not a buffer", 0

        def release(self):
            self.releases += 1

    refused = Unexportable()

    @contextlib.contextmanager
    def source(file):
        yield [refused]

    with pytest.raises(TypeError):
        native(source)
    assert refused.releases == 1
    assert not hashing_threads()

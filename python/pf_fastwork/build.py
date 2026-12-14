import contextlib
from collections.abc import Buffer, Callable, Iterable
from contextlib import AbstractContextManager
from typing import Protocol

from pirateface.seed import hybrid
from pirateface.work import checkpoint

from pf_fastwork._native import Committed, FileHasher, Finished, HashingPool

V2_HASH_BYTES = 32


class Span(Protocol):
    data: Buffer

    def release(self) -> None: ...


class SpanSource(Protocol):
    def __call__(self, file: dict) -> AbstractContextManager[Iterable[Span]]: ...


OnCommitted = Callable[[str, Committed], None]


def _hashes(joined):
    return [joined[start : start + V2_HASH_BYTES] for start in range(0, len(joined), V2_HASH_BYTES)]


def _keep_leaves(blocks, leaves):
    if blocks is None or not leaves:
        return
    count = len(leaves) // V2_HASH_BYTES
    blocks._file.write(leaves)
    blocks._count += count
    blocks._current[1] += count


def _add_without_losing_the_span(hasher, span):
    try:
        hasher.add(span.data, span.release)
    except BaseException:
        hasher.close()
        span.release()
        raise


def hash_file(
    pool: HashingPool,
    path: str,
    spans: Iterable[Span],
    piece_length: int,
    *,
    padded: bool,
    blocks=None,
    window: int | None = None,
    on_committed: OnCommitted | None = None,
) -> Finished:
    if blocks is not None:
        blocks.begin(path)
    keep_leaves = blocks is not None
    with FileHasher(pool, piece_length, pad_last_piece=padded, window=window, keep_leaves=keep_leaves) as hasher:
        for span in spans:
            _add_without_losing_the_span(hasher, span)
            committed = hasher.take_committed()
            _keep_leaves(blocks, committed.leaves)
            if on_committed is not None and committed.v1:
                on_committed(path, committed)
        finished = hasher.finish()
    _keep_leaves(blocks, finished.leaves)
    return finished


def _spans_of(open_spans, file):
    return open_spans(file) if file["size"] else contextlib.nullcontext(())


def build(
    repo: str,
    revision: str,
    job_files: list,
    trackers: list,
    piece_length: int,
    blocks=None,
    *,
    open_spans: SpanSource,
    workers: int | None = None,
    window: int | None = None,
    backend: str | None = None,
    on_committed: OnCommitted | None = None,
):
    files = checkpoint.sorted_files(job_files)
    padded = len(files) > 1
    per_piece = hybrid.blocks_per_piece(piece_length)
    piece_pad = hybrid._merkle([hybrid.ZERO] * per_piece, hybrid.ZERO)
    listed, tree, layers, v1_chunks, sums, pad_index = [], {}, {}, [], {}, 0
    with HashingPool(workers, backend=backend) as pool:
        for file in files:
            path = file["path"]
            with _spans_of(open_spans, file) as spans:
                finished = hash_file(
                    pool, path, spans, piece_length,
                    padded=padded, blocks=blocks, window=window, on_committed=on_committed,
                )
            root, layer = hybrid._file_v2(
                finished.size, _hashes(finished.tail_leaves), _hashes(finished.roots), per_piece, piece_length, piece_pad
            )
            sums[path] = finished.sha256
            v1_chunks.append(finished.v1)
            pad_index = hybrid._file_entries(
                listed, tree, layers, path.split("/"), finished.size, root, layer, piece_length, pad_index, padded
            )
    data, v1, v2 = hybrid._encode(repo.split("/")[1], trackers, piece_length, tree, listed, layers, b"".join(v1_chunks))
    return data, v1, v2, sums

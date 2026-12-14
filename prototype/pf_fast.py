"""Prototype of a parallel in-file hashing pipeline for pf work. Builds the same torrent as hybrid.build_from."""

import collections
import concurrent.futures
import ctypes
import ctypes.util
import hashlib
import http.client
import os
import struct
import threading
import urllib.parse

from pirateface.seed import hub, hybrid
from pirateface.work import checkpoint, source
from pirateface.work.errors import WorkError, WorkUnreachable

BLOCK = hybrid.BLOCK
SPAN = 32 << 20
HASH_WINDOW = 2
ZEROS = bytes(1 << 20)


class OpenSslSha256:
    _CONTEXT_BYTES = 112
    _lib = None

    @classmethod
    def _load(cls):
        if cls._lib is None:
            lib = ctypes.CDLL(ctypes.util.find_library("crypto"))
            lib.SHA256_Update.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
            cls._lib = lib
        return cls._lib

    def __init__(self):
        self._context = ctypes.create_string_buffer(self._CONTEXT_BYTES)
        self._load().SHA256_Init(self._context)

    def update(self, data):
        self._lib.SHA256_Update(self._context, (ctypes.c_char * len(data)).from_buffer(data), len(data))

    def checkpoint(self):
        words = struct.unpack_from("@8I2I", self._context.raw)
        return struct.pack(">Q8I", words[9] << 32 | words[8], *words[:8])

    def hexdigest(self):
        scratch = ctypes.create_string_buffer(self._context.raw, self._CONTEXT_BYTES)
        digest = ctypes.create_string_buffer(32)
        self._lib.SHA256_Final(digest, scratch)
        return digest.raw.hex()


class SpanFetcher:
    def __init__(self, url, headers, path, size, span, connections):
        self._url, self._headers, self._path = url, headers, path
        self._stop = threading.Event()
        self._direct, length = source._discover(url, headers, path, 0, size, self._pause)
        if length != size:
            raise WorkError(f"{path} is {length} bytes from Hugging Face, not {size}.")
        self._ranges = iter([(start, min(start + span, size) - 1) for start in range(0, size, span)])
        self._pool = concurrent.futures.ThreadPoolExecutor(connections, thread_name_prefix="pf-fetch")
        self._ahead = collections.deque()
        for _ in range(connections):
            self._submit()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def __iter__(self):
        while self._ahead:
            future = self._ahead.popleft()
            self._submit()
            yield future.result()

    def _pause(self, seconds):
        if self._stop.wait(seconds):
            raise source._Stopped

    def _submit(self):
        byte_range = next(self._ranges, None)
        if byte_range is not None:
            self._ahead.append(self._pool.submit(self._fetch, *byte_range))

    def _connect(self, start, end):
        url, headers = self._direct
        if url != self._url:
            try:
                return source._open(url, headers, self._path, start, end, source.CDN_TIMEOUT, self._pause)[0]
            except source._Refused:
                pass
        response, _ = source._open(self._url, self._headers, self._path, start, end, source.TIMEOUT, self._pause)
        self._direct = source._direct(self._url, response, self._headers)
        return response

    def _fetch(self, start, end):
        span = bytearray(end - start + 1)
        view, filled, drops = memoryview(span), 0, 0
        while filled < len(span):
            if self._stop.is_set():
                raise source._Stopped
            before, error = filled, None
            response = self._connect(start + filled, end)
            try:
                while filled < len(span):
                    count = response.readinto(view[filled:])
                    if not count:
                        break
                    filled += count
            except (OSError, http.client.HTTPException) as e:
                error = e
            finally:
                response.close()
            if filled < len(span):
                drops = 0 if filled > before else drops + 1
                if drops > source.ATTEMPTS:
                    raise WorkUnreachable(f"{self._path}: the connection to Hugging Face kept dropping ({error})")
                if not isinstance(error, TimeoutError):
                    self._pause(source._backoff(drops))
        return span


def _update_zeros(digest, count):
    while count:
        take = min(count, len(ZEROS))
        digest.update(ZEROS[:take])
        count -= take


def _hash_piece(piece, plen, padded):
    sha1 = hashlib.sha1(piece)
    if padded:
        _update_zeros(sha1, plen - len(piece))
    leaves = [hashlib.sha256(piece[i : i + BLOCK]).digest() for i in range(0, len(piece), BLOCK)]
    root = hybrid._merkle(leaves, hybrid.ZERO) if len(piece) == plen else None
    return sha1.digest(), leaves, root


def _add_blocks(blocks, leaves):
    blocks._file.write(b"".join(leaves))
    blocks._count += len(leaves)
    blocks._current[1] += len(leaves)


class FileHasher:
    def __init__(self, path, plen, padded, blocks, whole, pools, on_span):
        self._path, self._plen, self._padded, self._blocks = path, plen, padded, blocks
        self._whole, self._pieces_pool, self._whole_pool = whole, *pools
        self._on_span = on_span
        self._pending = collections.deque()
        self._size, self._v1, self._roots, self._tail = 0, [], [], []
        if blocks is not None:
            blocks.begin(path)

    def add(self, span):
        view = memoryview(span)
        whole = self._whole_pool.submit(self._whole.update, span)
        pieces = [
            self._pieces_pool.submit(_hash_piece, view[i : i + self._plen], self._plen, self._padded)
            for i in range(0, len(view), self._plen)
        ]
        self._pending.append((len(span), whole, pieces))
        while len(self._pending) > HASH_WINDOW:
            self._drain()

    def _drain(self):
        count, whole, pieces = self._pending.popleft()
        whole.result()
        for future in pieces:
            sha1, leaves, root = future.result()
            self._v1.append(sha1)
            if self._blocks is not None:
                _add_blocks(self._blocks, leaves)
            if root is None:
                self._tail = leaves
            else:
                self._roots.append(root)
        self._size += count
        if self._on_span:
            self._on_span(self._path, self._size, self._v1, self._roots, self._whole)

    def finish(self, piece_pad):
        while self._pending:
            self._drain()
        per_piece = hybrid.blocks_per_piece(self._plen)
        root, layer = hybrid._file_v2(self._size, self._tail, self._roots, per_piece, self._plen, piece_pad)
        return self._size, root, layer, b"".join(self._v1), self._whole.hexdigest()


def build(
    repo,
    revision,
    job_files,
    trackers,
    plen,
    blocks=None,
    *,
    connections=source.CONNECTIONS,
    workers=None,
    whole_factory=hashlib.sha256,
    span=SPAN,
    on_span=None,
):
    files = checkpoint.sorted_files(job_files)
    padded = len(files) > 1
    piece_pad = hybrid._merkle([hybrid.ZERO] * hybrid.blocks_per_piece(plen), hybrid.ZERO)
    span = max(span, plen)
    listed, tree, layers, v1_chunks, sums, pad_index = [], {}, {}, [], {}, 0
    pieces_pool = concurrent.futures.ThreadPoolExecutor(workers or os.cpu_count(), thread_name_prefix="pf-hash")
    whole_pool = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="pf-whole")
    with pieces_pool, whole_pool:
        for f in files:
            path = f["path"]
            hasher = FileHasher(path, plen, padded, blocks, whole_factory(), (pieces_pool, whole_pool), on_span)
            if f["size"]:
                quoted = f"{urllib.parse.quote(revision)}/{urllib.parse.quote(path)}"
                url = f"{source.HF}/{repo}/resolve/{quoted}"
                with SpanFetcher(url, hub.headers(), path, f["size"], span, connections) as fetcher:
                    for fetched in fetcher:
                        hasher.add(fetched)
            size, root, layer, pieces, sums[path] = hasher.finish(piece_pad)
            v1_chunks.append(pieces)
            parts = path.split("/")
            pad_index = hybrid._file_entries(listed, tree, layers, parts, size, root, layer, plen, pad_index, padded)
    data, v1, v2 = hybrid._encode(repo.split("/")[1], trackers, plen, tree, listed, layers, b"".join(v1_chunks))
    return data, v1, v2, sums

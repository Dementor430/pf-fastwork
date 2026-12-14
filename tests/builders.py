import ctypes.util
import dataclasses
import functools
import hashlib
from collections.abc import Callable

import pf_fast
import pf_fastwork
import pf_fastwork.build
from pirateface.seed import hybrid, proofs
from pirateface.work import build as stock_work
from pirateface.work import checkpoint
from pirateface.work.resumable_hash import ResumableSHA256

from bencoded import info_bytes
from prototype_spans import span_source

STOCK_WORK_LANE = "golden"


@dataclasses.dataclass(frozen=True)
class BuildRequest:
    endpoint: str
    repo: str
    revision: str
    files: tuple
    trackers: tuple
    piece_length: int
    span: int


@dataclasses.dataclass(frozen=True)
class BuildResult:
    torrent: bytes = dataclasses.field(repr=False)
    v1_infohash: str
    v2_infohash: str
    sha256_sums: dict
    block_hashes: bytes = dataclasses.field(repr=False)
    block_index: dict


@dataclasses.dataclass(frozen=True)
class Builder:
    name: str
    build: Callable[[BuildRequest], BuildResult] = dataclasses.field(repr=False)
    chooses_piece_length: bool = False
    unavailable_reason: Callable[[], str | None] = dataclasses.field(default=lambda: None, repr=False)

    def accepts(self, piece_length, total_size):
        return not self.chooses_piece_length or piece_length == hybrid.piece_length(total_size)


def sidecar(blocks):
    blocks.flush()
    blocks._file.seek(0)
    return blocks._file.read(), {path: tuple(entry) for path, entry in blocks._files.items()}


def _job_files(request):
    return [dict(f) for f in request.files]


def _prototype(whole_factory):
    def build(request):
        with proofs.BlockHashes() as blocks:
            torrent, v1, v2, sums = pf_fast.build(
                request.repo,
                request.revision,
                _job_files(request),
                list(request.trackers),
                request.piece_length,
                blocks,
                whole_factory=whole_factory,
                span=request.span,
            )
            return BuildResult(torrent, v1, v2, sums, *sidecar(blocks))

    return build


def _native(workers):
    def build(request):
        with proofs.BlockHashes() as blocks:
            torrent, v1, v2, sums = pf_fastwork.build.build(
                request.repo,
                request.revision,
                _job_files(request),
                list(request.trackers),
                request.piece_length,
                blocks,
                open_spans=span_source(request.repo, request.revision, request.span),
                workers=workers,
            )
            return BuildResult(torrent, v1, v2, sums, *sidecar(blocks))

    return build


class _IdleLease:
    def renew(self, strict=True):
        return 200

    def start(self):
        pass

    def stop(self):
        pass

    def note(self, count):
        pass


def _stock_work(threads):
    def build(request):
        files = _job_files(request)
        job = {"repoId": request.repo, "revision": request.revision, "leaseId": STOCK_WORK_LANE, "files": files}
        checkpoint.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.clear_files(STOCK_WORK_LANE)
        try:
            with proofs.BlockHashes() as blocks:
                torrent, manifest, v1 = stock_work.build(
                    job,
                    None,
                    list(request.trackers),
                    STOCK_WORK_LANE,
                    blocks,
                    saved=([], None),
                    lease=_IdleLease(),
                    threads=threads,
                )
                sums = {entry["path"]: entry["sha256"] for entry in manifest}
                v2 = hashlib.sha256(info_bytes(torrent)).hexdigest()
                return BuildResult(torrent, v1, v2, sums, *sidecar(blocks))
        finally:
            checkpoint.clear_files(STOCK_WORK_LANE)

    return build


@functools.cache
def _openssl_unavailable():
    if ctypes.util.find_library("crypto") is None:
        return "ctypes cannot find libcrypto, which pf_fast.OpenSslSha256 loads"
    return None


BUILDERS = [
    Builder("stock-work-threads1", _stock_work(1), chooses_piece_length=True),
    Builder("stock-work-threads4", _stock_work(4), chooses_piece_length=True),
    Builder("prototype-hashlib", _prototype(hashlib.sha256)),
    Builder("prototype-resumable", _prototype(ResumableSHA256)),
    Builder("prototype-openssl", _prototype(pf_fast.OpenSslSha256), unavailable_reason=_openssl_unavailable),
    Builder("prototype-native-sha256", _prototype(pf_fastwork.ResumableSha256)),
    Builder("native-workers1", _native(1)),
    Builder("native-workers4", _native(4)),
]

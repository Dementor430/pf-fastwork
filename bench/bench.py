import hashlib
import os
import sys

import ceiling
import measure

measure.require_isolation()

from pirateface import ui
from pirateface.seed import hybrid, proofs
from pirateface.work import build, checkpoint, source

JOB = measure.load_job()
FILES = JOB["files"]
TOTAL = measure.total_bytes(JOB)
MICRO_SMALL_UPDATES = 20000
MICRO_LARGE_UPDATES = 20
MICRO_LARGE_BYTES = 1 << 24


class FakeLease:
    done = 0

    def renew(self, strict=True):
        return 200

    def start(self):
        pass

    def stop(self):
        pass

    def note(self, n):
        self.done += n


def full(threads):
    assert str(checkpoint.STATE_FILE).startswith(os.environ["XDG_CONFIG_HOME"])
    checkpoint.clear_files("bench")
    checkpoint.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with measure.Stopwatch() as watch:
        with proofs.sidecar(checkpoint.blocks_path("bench")) as blocks:
            data, _, infohash = build.build(
                JOB, None, measure.TRACKERS, "bench", blocks,
                saved=([], None), lease=FakeLease(), threads=threads,
            )
    measure.emit(f"full threads={threads} infohash={infohash}", "build", TOTAL, watch, infohash)
    checkpoint.clear_files("bench")


def stream_only():
    with measure.Stopwatch() as watch:
        for f in FILES:
            with source.open_file(
                JOB["repoId"], JOB["revision"], f["path"], lambda n: None, lambda *a: None, expected_size=f["size"]
            ) as s:
                while s.read(hybrid.BLOCK):
                    pass
    measure.emit("stream only (fetch + whole-file sha256)", "fetch + whole-file sha256", TOTAL, watch)


def source_ceiling():
    with measure.Stopwatch() as watch:
        fetched = ceiling.fetch(source.HF, JOB)
    assert fetched == TOTAL
    measure.emit("source ceiling (plain fetch, no hashing)", "fetch only, no hashing", TOTAL, watch)


def _timed_updates(make, data, count):
    h = make()
    with measure.Stopwatch() as watch:
        for _ in range(count):
            h.update(data)
    return watch


def micro():
    import resumablesha256

    block = os.urandom(hybrid.BLOCK)
    big = os.urandom(MICRO_LARGE_BYTES)
    for name, make in [("sha256 openssl", hashlib.sha256), ("sha1 openssl", hashlib.sha1), ("resumablesha256", resumablesha256.sha256)]:
        small = _timed_updates(make, block, MICRO_SMALL_UPDATES)
        measure.emit(f"{name} in 16 KiB updates", f"{name}, 16 KiB updates", MICRO_SMALL_UPDATES * len(block), small)
        large = _timed_updates(make, big, MICRO_LARGE_UPDATES)
        measure.emit(f"{name} in 16 MiB updates", f"{name}, 16 MiB updates", MICRO_LARGE_UPDATES * len(big), large)


mode = sys.argv[1]
if mode == "full":
    if os.environ.get("BENCH_TQDM"):
        from tqdm import tqdm
        ui.work_progress = lambda size: tqdm(total=size, unit="B", unit_scale=True, file=open(os.devnull, "w"))
    full(int(sys.argv[2]))
elif mode == "stream":
    stream_only()
elif mode == "ceiling":
    source_ceiling()
else:
    micro()

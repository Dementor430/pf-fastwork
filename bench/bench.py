import hashlib
import os
import sys
import time

from pirateface import ui
from pirateface.seed import hybrid, proofs
from pirateface.work import build, checkpoint, source

GIB = 1 << 30
FILES = [{"path": "a.bin", "size": 3 * GIB}, {"path": "b.bin", "size": GIB}]
TOTAL = sum(f["size"] for f in FILES)
JOB = {"repoId": "org/model", "revision": "rev0", "leaseId": "bench", "files": FILES}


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


def report(label, seconds, size=TOTAL):
    cpu = time.process_time()
    print(f"{label}: {seconds:.2f} s wall, {size / seconds / 1e6:.0f} MB/s, {cpu:.2f} s cpu", flush=True)


def full(threads):
    assert str(checkpoint.STATE_FILE).startswith(os.environ["XDG_CONFIG_HOME"])
    checkpoint.clear_files("bench")
    checkpoint.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    with proofs.sidecar(checkpoint.blocks_path("bench")) as blocks:
        data, _, infohash = build.build(
            JOB, None, ["http://tracker.invalid/announce"], "bench", blocks,
            saved=([], None), lease=FakeLease(), threads=threads,
        )
    report(f"full threads={threads} infohash={infohash}", time.perf_counter() - started)
    checkpoint.clear_files("bench")


def stream_only():
    started = time.perf_counter()
    for f in FILES:
        with source.open_file("org/model", "rev0", f["path"], lambda n: None, lambda *a: None, expected_size=f["size"]) as s:
            while s.read(hybrid.BLOCK):
                pass
    report("stream only (fetch + whole-file sha256)", time.perf_counter() - started)


def micro():
    import resumablesha256

    block = os.urandom(hybrid.BLOCK)
    big = os.urandom(1 << 24)
    for name, make in [("sha256 openssl", hashlib.sha256), ("sha1 openssl", hashlib.sha1), ("resumablesha256", resumablesha256.sha256)]:
        h = make()
        started = time.perf_counter()
        for _ in range(20000):
            h.update(block)
        small = 20000 * hybrid.BLOCK / (time.perf_counter() - started) / 1e6
        h = make()
        started = time.perf_counter()
        for _ in range(20):
            h.update(big)
        large = 20 * len(big) / (time.perf_counter() - started) / 1e6
        print(f"{name}: {small:.0f} MB/s in 16 KiB updates, {large:.0f} MB/s in 16 MiB updates", flush=True)


mode = sys.argv[1]
if mode == "full":
    if os.environ.get("BENCH_TQDM"):
        from tqdm import tqdm
        ui.work_progress = lambda size: tqdm(total=size, unit="B", unit_scale=True, file=open(os.devnull, "w"))
    full(int(sys.argv[2]))
elif mode == "stream":
    stream_only()
else:
    micro()

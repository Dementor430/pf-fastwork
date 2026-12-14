import hashlib
import os
import sys
import threading
import time
from pathlib import Path

import resumablesha256

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prototype"))
import pf_fast
from pirateface.seed import hybrid, proofs

GIB = 1 << 30
TRACKERS = ["http://tracker.invalid/announce"]
class Resumable:
    def __init__(self):
        self._hash = resumablesha256.sha256()

    def update(self, data):
        self._hash.update(bytes(data))

    def hexdigest(self):
        return self._hash.hexdigest()


WHOLE = {"hashlib": hashlib.sha256, "resumable": Resumable, "openssl": pf_fast.OpenSslSha256}


def speed():
    files = [{"path": "a.bin", "size": 3 * GIB}, {"path": "b.bin", "size": GIB}]
    whole, workers = sys.argv[2], int(sys.argv[3])
    checkpoints = []
    started = time.perf_counter()
    with proofs.BlockHashes() as blocks:
        _, v1, _, _ = pf_fast.build(
            "org/model", "rev0", files, TRACKERS, hybrid.piece_length(4 * GIB), blocks,
            workers=workers, whole_factory=WHOLE[whole],
            on_span=(lambda path, size, v1, roots, state: checkpoints.append(state.checkpoint())) if whole == "openssl" else None,
        )
    seconds = time.perf_counter() - started
    print(f"fast whole={whole} workers={workers} infohash={v1}: {seconds:.2f} s wall, {4 * GIB / seconds / 1e6:.0f} MB/s, {time.process_time():.2f} s cpu", flush=True)


def same(root, repo, names, span):
    plen = 262144
    sums, files = {}, [{"path": n, "size": (root / n).stat().st_size} for n in names]
    with proofs.BlockHashes() as blocks:
        expected = hybrid.build_from("small", hybrid.from_folder(root, [n.split("/") for n in names]), TRACKERS, plen, sums, blocks)
        blocks._file.seek(0)
        expected_blocks = blocks._file.read()
    for whole in WHOLE:
        with proofs.BlockHashes() as blocks:
            data, v1, v2, got = pf_fast.build(repo, "rev0", files, TRACKERS, plen, blocks, whole_factory=WHOLE[whole], span=span)
            blocks._file.seek(0)
            ok = (data, v1, v2) == expected and got == sums and blocks._file.read() == expected_blocks
        print(f"identical={ok} files={len(names)} span={span} whole={whole}", flush=True)


def gil():
    data = bytearray(os.urandom(1 << 28))
    for name, make in WHOLE.items():
        started = time.perf_counter()
        make().update(data)
        one = time.perf_counter() - started
        threads = [threading.Thread(target=lambda: make().update(data)) for _ in range(2)]
        started = time.perf_counter()
        [t.start() for t in threads]
        [t.join() for t in threads]
        two = time.perf_counter() - started
        print(f"{name}: one thread {len(data) / one / 1e6:.0f} MB/s, two threads take {two / one:.2f}x the time of one", flush=True)


mode = sys.argv[1]
if mode == "speed":
    speed()
elif mode == "gil":
    gil()
else:
    root = Path(sys.argv[2])
    same(root, "org/small", ["big.bin", "empty.bin", "exact.bin", "sub/mid.bin", "tiny.txt"], 1 << 20)
    same(root, "org/small", ["big.bin", "empty.bin", "exact.bin", "sub/mid.bin", "tiny.txt"], 32 << 20)
    same(root, "org/small", ["big.bin"], 1 << 20)
    same(root, "org/small", ["tiny.txt"], 1 << 20)

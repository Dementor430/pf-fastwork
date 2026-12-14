import json
import os
import resource
import signal
import ssl
import sys
import time
from importlib import metadata
from pathlib import Path

import isolation
import lifetime

GIB = 1 << 30
DEFAULT_JOB = {
    "repoId": "org/model",
    "revision": "rev0",
    "leaseId": "bench",
    "files": [{"path": "a.bin", "size": 3 * GIB}, {"path": "b.bin", "size": GIB}],
}
TRACKERS = ["http://tracker.invalid/announce"]
PREFIX = "RESULT "
PACKAGES = ("pirateface", "resumablesha256", "tqdm")


def require_isolation():
    lifetime.die_with_parent(signal.SIGKILL)
    found = isolation.violations(os.environ)
    if found:
        sys.exit("refusing to run outside the benchmark sandbox:\n" + "\n".join(f"  {problem}" for problem in found))


def load_job(env=os.environ):
    path = env.get("BENCH_JOB")
    return json.loads(Path(path).read_text()) if path else DEFAULT_JOB


def total_bytes(job):
    return sum(f["size"] for f in job["files"])


class Stopwatch:
    def __enter__(self):
        self._wall, self._cpu = time.perf_counter(), time.process_time()
        return self

    def __exit__(self, *exc):
        self.wall_s = time.perf_counter() - self._wall
        self.cpu_s = time.process_time() - self._cpu


def _installed(package):
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def result_line(metric, size, wall_s, cpu_s, infohash=None):
    record = {
        "metric": metric,
        "bytes": size,
        "wall_s": wall_s,
        "cpu_s": cpu_s,
        "mb_per_s": size / wall_s / 1e6,
        "infohash": infohash,
        "max_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "python": sys.version.split()[0],
        "openssl": ssl.OPENSSL_VERSION,
        **{package: _installed(package) for package in PACKAGES},
    }
    return PREFIX + json.dumps(record)


def emit(label, metric, size, watch, infohash=None):
    print(f"{label}: {watch.wall_s:.2f} s wall, {size / watch.wall_s / 1e6:.0f} MB/s, {watch.cpu_s:.2f} s cpu", flush=True)
    print(result_line(metric, size, watch.wall_s, watch.cpu_s, infohash), flush=True)

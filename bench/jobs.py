import contextlib
import dataclasses
import fcntl
import json
import os
import random
from pathlib import Path

MIB = 1 << 20
GIB = 1 << 30
CHUNK = 16 * MIB
SEED_VERSION = 1
FREE_MARGIN = GIB
REVISION = "rev0"
EDGE_SIZES = (0, 1, 16383, 16384, 16385, 262143, 262144, 262145, MIB - 1)
MANY_SMALL_COUNT = 320
MANY_SMALL_FOLDERS = 8
HUGE_STOCK_INFOHASHES = {20: "bae260c7d40e90317d5a4b8b48d9bd498f90d2a8"}


class NotEnoughDisk(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Job:
    name: str
    repo: str
    revision: str
    files: tuple
    stock_infohash: str | None = None

    @property
    def total_bytes(self):
        return sum(size for _, size in self.files)

    def payload(self):
        return {
            "repoId": self.repo,
            "revision": self.revision,
            "leaseId": "bench",
            "files": [{"path": path, "size": size} for path, size in self.files],
        }


def many_small():
    sizes = random.Random("many-small-sizes")
    drawn = [sizes.randrange(1, MIB) for _ in range(MANY_SMALL_COUNT - len(EDGE_SIZES))]
    files = []
    for index, size in enumerate([*EDGE_SIZES, *drawn]):
        folder = index % (MANY_SMALL_FOLDERS + 1)
        name = f"file-{index:03d}.bin"
        files.append((name if folder == MANY_SMALL_FOLDERS else f"shard-{folder}/{name}", size))
    return Job("small", "org/manysmall", REVISION, tuple(files), "55a47152ab927fca434cce2805dd237b4a749744")


def huge(gib):
    return Job("huge", "org/huge", REVISION, (("huge.bin", gib * GIB),), HUGE_STOCK_INFOHASHES.get(gib))


MODEL = Job("model", "org/model", REVISION, (("a.bin", 3 * GIB), ("b.bin", GIB)), "dac9309c849ff54d06af717bb9754e63c51d63d1")
MANY_SMALL = many_small()


def content(repo, path, size):
    source = random.Random(f"{SEED_VERSION}:{repo}:{path}")
    for start in range(0, size, CHUNK):
        yield source.randbytes(min(CHUNK, size - start))


def _relative(job, path):
    return f"{job.repo}/resolve/{job.revision}/{path}"


def _manifest_path(bench_dir):
    return Path(bench_dir) / "manifest.json"


def _load_manifest(bench_dir):
    path = _manifest_path(bench_dir)
    return json.loads(path.read_text()) if path.exists() else {}


def _save_manifest(bench_dir, manifest):
    path = _manifest_path(bench_dir)
    scratch = path.with_name(f"{path.name}.{os.getpid()}")
    scratch.write_text(json.dumps(manifest, indent=0, sort_keys=True))
    scratch.replace(path)


def _missing(job, bench_dir, manifest):
    web = Path(bench_dir) / "web"
    expected = {"size": None, "seed": SEED_VERSION}
    for path, size in job.files:
        relative = _relative(job, path)
        target = web / relative
        generated = manifest.get(relative) == expected | {"size": size}
        if not (generated and target.is_file() and target.stat().st_size == size):
            yield path, size


def missing_bytes(job, bench_dir):
    return sum(size for _, size in _missing(job, bench_dir, _load_manifest(bench_dir)))


def require_free_space(needed, free, where):
    if needed and needed + FREE_MARGIN > free:
        raise NotEnoughDisk(
            f"{where} needs {(needed + FREE_MARGIN) / GIB:.1f} GiB for benchmark data "
            f"but has {free / GIB:.1f} GiB free"
        )


@contextlib.contextmanager
def _locked(bench_dir):
    Path(bench_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(bench_dir) / "data.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def materialize(job, bench_dir, on_progress=lambda count: None):
    web = Path(bench_dir) / "web"
    with _locked(bench_dir):
        manifest = _load_manifest(bench_dir)
        for path, size in list(_missing(job, bench_dir, manifest)):
            relative = _relative(job, path)
            target = web / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            scratch = target.with_name(f"{target.name}.{os.getpid()}.part")
            with open(scratch, "wb") as out:
                for chunk in content(job.repo, path, size):
                    out.write(chunk)
                    on_progress(len(chunk))
            scratch.replace(target)
            manifest[relative] = {"size": size, "seed": SEED_VERSION}
            if size >= CHUNK:
                _save_manifest(bench_dir, manifest)
        _save_manifest(bench_dir, manifest)

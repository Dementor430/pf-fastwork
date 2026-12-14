import dataclasses
import fnmatch

PYTHON = "3.13"


@dataclasses.dataclass(frozen=True)
class Variant:
    name: str
    script: str
    args: tuple
    env: dict = dataclasses.field(default_factory=dict)
    uses_job: bool = True
    reference: bool = False

    def command(self, bench_root):
        return [
            "uv", "run", "--no-project", "--managed-python", "-p", PYTHON,
            "--with-requirements", f"{bench_root}/requirements.txt",
            "python", f"{bench_root}/{self.script}", *self.args,
        ]


TQDM = {"BENCH_TQDM": "1"}

VARIANTS = (
    Variant("source ceiling", "bench.py", ("ceiling",)),
    Variant("stock threads=1", "bench.py", ("full", "1"), reference=True),
    Variant("stock threads=1 tqdm to /dev/null", "bench.py", ("full", "1"), env=TQDM, reference=True),
    Variant("stock threads=4", "bench.py", ("full", "4"), reference=True),
    Variant("stock threads=4 tqdm to /dev/null", "bench.py", ("full", "4"), env=TQDM, reference=True),
    Variant("stock stream only", "bench.py", ("stream",)),
    Variant("prototype hashlib workers=2", "bench_fast.py", ("speed", "hashlib", "2")),
    Variant("prototype openssl workers=2", "bench_fast.py", ("speed", "openssl", "2")),
    Variant("prototype hashlib workers=16", "bench_fast.py", ("speed", "hashlib", "16")),
    Variant("prototype resumable workers=2", "bench_fast.py", ("speed", "resumable", "2")),
    Variant("fetch only stock", "bench_fetch.py", ("stock",)),
    Variant("fetch only prototype", "bench_fetch.py", ("prototype",)),
    Variant("fetch only pf_fastwork", "bench_fetch.py", ("fetcher",)),
    Variant("fetch only pf_fastwork one file at a time", "bench_fetch.py", ("fetcher-one-file-at-a-time",)),
    Variant("fetch only pf_fastwork no connection reuse", "bench_fetch.py", ("fetcher-no-reuse",)),
    Variant("micro", "bench.py", ("micro",), uses_job=False),
)


@dataclasses.dataclass(frozen=True)
class Step:
    run: int
    job: str
    variant: Variant


NO_JOB = "-"


def schedule(job_names, selected, runs):
    steps = []
    on_jobs = [v for v in selected if v.uses_job]
    for run in range(1, runs + 1):
        first = (run - 1) % len(on_jobs) if on_jobs else 0
        rotated = on_jobs[first:] + on_jobs[:first]
        steps += [Step(run, job, v) for job in job_names for v in rotated]
        steps += [Step(run, NO_JOB, v) for v in selected if not v.uses_job]
    return steps


def _matches(name, pattern):
    return pattern.lower() in name.lower() or fnmatch.fnmatchcase(name.lower(), pattern.lower())


def select(patterns):
    if not patterns:
        return list(VARIANTS)
    unmatched = [p for p in patterns if not any(_matches(v.name, p) for v in VARIANTS)]
    if unmatched:
        raise ValueError(f"no variant matches {', '.join(unmatched)}; known: {', '.join(v.name for v in VARIANTS)}")
    return [v for v in VARIANTS if any(_matches(v.name, p) for p in patterns)]

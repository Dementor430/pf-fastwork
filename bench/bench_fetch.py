import sys
import urllib.parse
from pathlib import Path

import measure

measure.require_isolation()

REPOSITORY = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPOSITORY / "prototype"), str(REPOSITORY / "python")]
import pf_fast
from pf_fastwork.fetch import FileRequest, HttpFetcher
from pirateface.seed import hub, hybrid
from pirateface.work import source

JOB = measure.load_job()
FILES = JOB["files"]
TOTAL = measure.total_bytes(JOB)
METRIC = "fetch only, no hashing"


class NoHash:
    def update(self, data):
        pass

    def hexdigest(self):
        return ""


def stock():
    fetched = 0
    for f in FILES:
        with source.open_file(
            JOB["repoId"], JOB["revision"], f["path"], lambda count: None, lambda *end: None,
            sha=NoHash(), expected_size=f["size"],
        ) as stream:
            while block := stream.read(hybrid.BLOCK):
                fetched += len(block)
    return fetched


def prototype():
    fetched = 0
    for f in FILES:
        if not f["size"]:
            continue
        quoted = f"{urllib.parse.quote(JOB['revision'])}/{urllib.parse.quote(f['path'])}"
        url = f"{source.HF}/{JOB['repoId']}/resolve/{quoted}"
        with pf_fast.SpanFetcher(url, hub.headers(), f["path"], f["size"], pf_fast.SPAN, source.CONNECTIONS) as spans:
            for span in spans:
                fetched += len(span)
    return fetched


def _requests():
    return [FileRequest(JOB["repoId"], JOB["revision"], f["path"], f["size"]) for f in FILES]


def _drain(opened):
    fetched = 0
    with opened:
        for span in opened:
            fetched += len(span.data)
            span.release()
    return fetched


def fetcher(reuse_connections=True):
    with HttpFetcher(reuse_connections=reuse_connections) as fetching:
        return sum(_drain(opened) for opened in [fetching.open(request) for request in _requests()])


def fetcher_one_file_at_a_time():
    with HttpFetcher() as fetching:
        return sum(_drain(fetching.open(request)) for request in _requests())


MODES = {
    "stock": ("stock stream in 16 KiB reads", stock),
    "prototype": ("prototype SpanFetcher", prototype),
    "fetcher": ("pf_fastwork fetcher, files opened ahead", fetcher),
    "fetcher-one-file-at-a-time": ("pf_fastwork fetcher, one file at a time", fetcher_one_file_at_a_time),
    "fetcher-no-reuse": ("pf_fastwork fetcher, a connection per request", lambda: fetcher(reuse_connections=False)),
}

label, run = MODES[sys.argv[1]]
with measure.Stopwatch() as watch:
    fetched = run()
assert fetched == TOTAL, f"fetched {fetched} of {TOTAL} bytes"
measure.emit(f"fetch only ({label})", METRIC, TOTAL, watch)

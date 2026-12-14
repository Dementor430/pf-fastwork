import sys
from pathlib import Path

import measure

measure.require_isolation()

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "prototype"), str(ROOT / "tests")]

import pf_fast
import pf_fastwork.build
from pirateface.seed import hybrid, proofs
from prototype_spans import span_source


def main(workers, window=None):
    job = measure.load_job()
    total = measure.total_bytes(job)
    repo, revision = job["repoId"], job["revision"]
    with measure.Stopwatch() as watch, proofs.BlockHashes() as blocks:
        _, v1, _, _ = pf_fastwork.build.build(
            repo, revision, job["files"], measure.TRACKERS, hybrid.piece_length(total), blocks,
            open_spans=span_source(repo, revision, pf_fast.SPAN), workers=workers, window=window,
        )
    measure.emit(f"native workers={workers} window={window or pf_fastwork.DEFAULT_WINDOW} infohash={v1}", "build", total, watch, v1)


main(*map(int, sys.argv[1:]))

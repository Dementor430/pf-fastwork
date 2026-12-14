import dataclasses
import json
import statistics

import stats
import table

PREFIX = "RESULT "
HEADERS = ["Job", "Variant", "Metric", "Runs", "Median MB/s", "Min", "Max", "Spread", "CPU s", "Torrent", "CPU", "SHA-NI"]
NUMERIC = (3, 4, 5, 6, 7, 8)


@dataclasses.dataclass(frozen=True)
class Row:
    job: str
    variant: str
    metric: str
    speed: stats.Summary | None
    cpu_s: float | None
    failed: int
    infohashes: tuple
    torrent: str


def parse(stdout):
    return [json.loads(line[len(PREFIX):]) for line in stdout.splitlines() if line.startswith(PREFIX)]


def _hashes(records):
    return tuple(sorted({r["infohash"] for r in records if r.get("infohash")}))


def _verdict(group, reference_hashes):
    hashes = _hashes(group)
    if not hashes:
        return "-"
    if not reference_hashes:
        return "no stock run"
    if len(reference_hashes) > 1 or hashes != reference_hashes:
        return "DIFFERS"
    return "reference" if any(r.get("reference") for r in group) else "same as stock"


def summarize(records):
    groups = {}
    for record in records:
        groups.setdefault((record["job"], record["variant"], record["metric"]), []).append(record)
    rows = []
    for (job, variant, metric), group in groups.items():
        measured = [r for r in group if r["status"] == "ok"]
        reference = _hashes([r for r in records if r["job"] == job and r.get("reference")])
        rows.append(
            Row(
                job=job,
                variant=variant,
                metric=metric,
                speed=stats.summarize([r["mb_per_s"] for r in measured]) if measured else None,
                cpu_s=statistics.median(r["cpu_s"] for r in measured) if measured else None,
                failed=len(group) - len(measured),
                infohashes=_hashes(group),
                torrent=_verdict(group, reference),
            )
        )
    return rows


def problems(rows):
    found = []
    for row in rows:
        where = f"{row.job} / {row.variant}"
        if row.torrent == "DIFFERS":
            found.append(f"{where}: torrent differs from stock")
        if row.failed:
            found.append(f"{where}: {row.failed} failed run{'s' if row.failed > 1 else ''}")
    return found


def _speed(mb_per_s):
    return f"{mb_per_s:.1f}" if mb_per_s < 10 else f"{mb_per_s:.0f}"


def _cells(row, cpu_model, sha_ni):
    if row.speed is None:
        measured = [f"0 ({row.failed} failed)", "-", "-", "-", "-", "-"]
    else:
        runs = f"{row.speed.runs} ({row.failed} failed)" if row.failed else str(row.speed.runs)
        measured = [
            runs,
            _speed(row.speed.median),
            _speed(row.speed.low),
            _speed(row.speed.high),
            f"{row.speed.spread_percent:.0f}%",
            f"{row.cpu_s:.1f}",
        ]
    return [row.job, row.variant, row.metric, *measured, row.torrent, cpu_model, sha_ni]


def render(rows, cpu_model, sha_ni):
    return table.render(HEADERS, [_cells(row, cpu_model, sha_ni) for row in rows], right=NUMERIC)


def summary_record(row, machine):
    speed = row.speed
    return {
        "type": "summary",
        "job": row.job,
        "variant": row.variant,
        "metric": row.metric,
        "runs": speed.runs if speed else 0,
        "failed": row.failed,
        "median_mb_per_s": round(speed.median, 1) if speed else None,
        "min_mb_per_s": round(speed.low, 1) if speed else None,
        "max_mb_per_s": round(speed.high, 1) if speed else None,
        "median_cpu_s": round(row.cpu_s, 2) if speed else None,
        "torrent": row.torrent,
        "infohashes": list(row.infohashes),
        **machine,
    }

#!/usr/bin/env python3
import argparse
import contextlib
import datetime
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import hf
import isolation
import jobs
import lifetime
import machine
import results
import server
import variants

BENCH_ROOT = Path(__file__).resolve().parent
LOCAL_JOBS = {"model": jobs.MODEL, "small": jobs.MANY_SMALL}
MIN_HUGE_GIB = 20
HF_JOB = "hf"
SCRATCH = ("nginx", "config", "cache", "seeds")
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
EXPECTED_FAILURES = (ValueError, OSError, jobs.NotEnoughDisk, server.ServerError)


def default_bench_dir():
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return str(Path(cache) / "pf-fastwork" / "bench")


def _job_names(text):
    names = [] if text == "none" else text.split(",")
    unknown = [name for name in names if name not in LOCAL_JOBS]
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown job {', '.join(unknown)}; choose from {', '.join(LOCAL_JOBS)} or none")
    return names


def _positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def parse_options(argv):
    parser = argparse.ArgumentParser(
        description="Benchmark stock pf work hashing and the prototype against a local nginx. Never contacts pirateface.co."
    )
    parser.add_argument("--bench-dir", default=default_bench_dir(), help="where benchmark data and results live (default: %(default)s)")
    parser.add_argument("--port", type=int, help="nginx port on 127.0.0.1 (default: any free port)")
    parser.add_argument("--tls", action="store_true", help="serve the local jobs over TLS with a certificate made for this run")
    parser.add_argument("--runs", type=_positive, default=3, help="runs per variant (default: %(default)s)")
    parser.add_argument("--jobs", type=_job_names, default=["model", "small"], help="comma-separated local jobs: model, small, or none (default: model,small)")
    parser.add_argument("--variants", default="", help="comma-separated name parts or globs; see --list (default: all)")
    parser.add_argument("--huge", action="store_true", help="also run a single-file job of --huge-gib GiB")
    parser.add_argument("--huge-gib", type=int, default=MIN_HUGE_GIB, help="size of the --huge file (default: %(default)s)")
    parser.add_argument("--hf-repo", help="also run against this public Hugging Face model repo, anonymously and read-only")
    parser.add_argument("--hf-revision", default="main", help="revision of --hf-repo; pinned to its commit (default: %(default)s)")
    parser.add_argument("--hf-max-gib", type=int, default=2, help="largest --hf-repo to accept (default: %(default)s)")
    parser.add_argument("--json", help="where to write JSON lines (default: BENCH_DIR/runs/RUN/results.jsonl)")
    parser.add_argument("--list", action="store_true", help="list variants and exit")
    options = parser.parse_args(argv)
    if options.huge and options.huge_gib < MIN_HUGE_GIB:
        parser.error(f"--huge-gib must be at least {MIN_HUGE_GIB}")
    return options


def local_jobs(options):
    return [LOCAL_JOBS[name] for name in options.jobs] + ([jobs.huge(options.huge_gib)] if options.huge else [])


def say(message):
    print(message, file=sys.stderr, flush=True)


def _stop_group(process):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _run(command, env, log_path):
    with open(log_path, "w") as log:
        process = subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True,
            start_new_session=True, preexec_fn=lifetime.die_with_parent,
        )
        try:
            stdout, _ = process.communicate()
        except BaseException:
            _stop_group(process)
            raise
        log.write(stdout)
    return process.returncode, stdout


def run_step(step, command, env, log_path, context):
    started = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    load = os.getloadavg()[0]
    code, stdout = _run(command, env, log_path)
    shared = {
        "type": "run",
        "time": started,
        "job": step.job,
        "variant": step.variant.name,
        "run": step.run,
        "reference": step.variant.reference,
        "load_1m_before": load,
        **context,
    }
    measured = results.parse(stdout) if code == 0 else []
    if not measured:
        return [shared | {"status": "failed", "metric": "-", "exit_code": code, "log": str(log_path)}]
    return [shared | {"status": "ok"} | result for result in measured]


def _prepare_data(local, bench_dir):
    needed = sum(jobs.missing_bytes(job, bench_dir) for job in local)
    bench_dir.mkdir(parents=True, exist_ok=True)
    jobs.require_free_space(needed, shutil.disk_usage(bench_dir).free, str(bench_dir))
    for job in local:
        missing = jobs.missing_bytes(job, bench_dir)
        if missing:
            say(f"generating {missing / jobs.GIB:.2f} GiB for job {job.name} in {bench_dir}")
        jobs.materialize(job, bench_dir)
        _read_into_page_cache(job, bench_dir)


def _read_into_page_cache(job, bench_dir):
    for path, _ in job.files:
        with open(bench_dir / "web" / job.repo / "resolve" / job.revision / path, "rb") as f:
            while f.read(jobs.CHUNK):
                pass


def _commit():
    done = subprocess.run(["git", "-C", str(BENCH_ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def _describe_job(name, payload, source):
    total = sum(f["size"] for f in payload["files"])
    size = f"{total / jobs.GIB:.2f} GiB" if total >= jobs.GIB else f"{total / jobs.MIB:.1f} MiB"
    return f"{name} = {payload['repoId']} at revision {payload['revision'][:12]}, {len(payload['files'])} files, {size}, from {source}"


def _first(records, key):
    return next((r[key] for r in records if r.get(key)), "unknown")


def report(records, rows, facts, job_lines, options, results_path):
    cpu = machine.detect()
    reference = {}
    for row in rows:
        if row.torrent == "reference":
            reference.setdefault(row.job, row.infohashes[0])
    lines = [
        "## pf-fastwork benchmark",
        "",
        f"- Date: {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC, commit {_commit()}",
        f"- CPU: {cpu.model}, {facts['logical_cpus']} logical CPUs, SHA-NI: {cpu.sha_ni_label}, "
        f"AVX2: {machine.label(cpu.avx2)}, AVX-512: {machine.label(cpu.avx512)}",
        f"- Virtualization: {facts['virtualization']}, kernel {facts['kernel']}",
        f"- Worker Python {_first(records, 'python')}, {_first(records, 'openssl')}, "
        f"pirateface {_first(records, 'pirateface')}, resumablesha256 {_first(records, 'resumablesha256')}, tqdm {_first(records, 'tqdm')}",
        f"- 1-minute load average before the runs: {min(r['load_1m_before'] for r in records):.1f} to "
        f"{max(r['load_1m_before'] for r in records):.1f} on {facts['logical_cpus']} logical CPUs",
        f"- Runs per variant: {options.runs}, variants interleaved round by round; MB = 10^6 bytes",
        *[f"- {line}" if line.startswith("WARNING") else f"- Job {line}" for line in job_lines],
        *[f"- Stock v1 infohash of {job}: {infohash}" for job, infohash in reference.items()],
        "",
        results.render(rows, cpu.model, cpu.sha_ni_label),
        "",
        "```json",
        *[json.dumps(results.summary_record(row, facts)) for row in rows],
        "```",
        "",
        f"Every single run as JSON lines: {results_path}",
    ]
    return "\n".join(lines)


def _terminate(signum, frame):
    raise SystemExit(128 + signum)


def main(argv):
    try:
        return run(parse_options(argv))
    except EXPECTED_FAILURES as e:
        sys.exit(f"benchmark aborted: {e}")


def run(options):
    selected = variants.select([p for p in options.variants.split(",") if p])
    if options.list:
        print("\n".join(v.name for v in variants.VARIANTS))
        return 0
    for signum in STOP_SIGNALS:
        signal.signal(signum, _terminate)
    bench_dir = Path(options.bench_dir).resolve()
    run_dir = bench_dir / "runs" / f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}"
    results_path = Path(options.json).resolve() if options.json else run_dir / "results.jsonl"
    facts = machine.describe()
    uses_jobs = any(v.uses_job for v in selected)
    local = local_jobs(options) if uses_jobs else []
    payloads, endpoints, trust, job_lines, records, warnings = {}, {}, {}, [], [], []
    try:
        with contextlib.ExitStack() as stack:
            (run_dir / "logs").mkdir(parents=True)
            results_path.parent.mkdir(parents=True, exist_ok=True)
            if local:
                _prepare_data(local, bench_dir)
                warnings = machine.page_cache_warnings({job.name: job.total_bytes for job in local}, machine.available_memory())
                for warning in warnings:
                    say(f"WARNING {warning}")
                nginx = stack.enter_context(server.Nginx(run_dir / "nginx", bench_dir / "web", options.port or server.free_port(), options.tls))
                say(f"nginx serves {bench_dir / 'web'} on {nginx.endpoint}")
                for job in local:
                    payloads[job.name], endpoints[job.name], trust[job.name] = job.payload(), nginx.endpoint, nginx.worker_env
                    job_lines.append(_describe_job(job.name, job.payload(), "local nginx over TLS" if options.tls else "local nginx"))
            if options.hf_repo and uses_jobs:
                payload = hf.fetch_job(options.hf_repo, options.hf_revision)
                hf.require_at_most(payload, options.hf_max_gib)
                payloads[HF_JOB], endpoints[HF_JOB] = payload, hf.ENDPOINT
                job_lines.append(_describe_job(HF_JOB, payload, f"{hf.ENDPOINT} (anonymous, read-only)"))
            endpoints[variants.NO_JOB] = f"http://{server.HOST}:9"
            steps = variants.schedule(list(payloads), selected, options.runs)
            if not steps:
                sys.exit("nothing to run: no job selected and no variant that runs without one")
            with open(results_path, "a") as out:
                for number, step in enumerate(steps, 1):
                    env = isolation.worker_env(os.environ, str(run_dir), endpoints[step.job]) | trust.get(step.job, {}) | step.variant.env
                    if step.variant.uses_job:
                        job_file = run_dir / f"job-{step.job}.json"
                        job_file.write_text(json.dumps(payloads[step.job]))
                        env["BENCH_JOB"] = str(job_file)
                    context = facts | {"source": endpoints[step.job] if step.variant.uses_job else "none"}
                    produced = run_step(step, step.variant.command(BENCH_ROOT), env, run_dir / "logs" / f"{number:03d}.log", context)
                    for record in produced:
                        out.write(json.dumps(record) + "\n")
                        speed = f"{record['mb_per_s']:.0f} MB/s" if record["status"] == "ok" else f"FAILED, see {record['log']}"
                        say(f"[{number}/{len(steps)}] {step.job} / {step.variant.name} / {record['metric']} run {step.run}: {speed}")
                    out.flush()
                    records += produced
                rows = results.summarize(records, {job.name: job.stock_infohash for job in local})
                for row in rows:
                    out.write(json.dumps(results.summary_record(row, facts)) + "\n")
    finally:
        for name in SCRATCH:
            shutil.rmtree(run_dir / name, ignore_errors=True)
    print(report(records, rows, facts, job_lines + [f"WARNING: {w}" for w in warnings], options, results_path))
    found = results.problems(rows)
    for problem in found:
        say(f"PROBLEM {problem}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

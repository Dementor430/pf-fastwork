# pf-fastwork
Unofficial faster hashing pipeline for pirateface's pf work

## Tests

```
nix-shell --run 'uv run --locked pytest'
```

The golden suite in `tests/` builds every case with stock `pirateface==0.3.0` and with each builder registered in `tests/builders.py`, and fails on any byte of difference. It talks only to an in-process fake hub on 127.0.0.1.

`uv` builds the native extension `pf_fastwork._native` with maturin before the tests run, so the command needs the Rust toolchain and C compiler of the Nix shell.

## Native core

```
nix-shell --run 'crates/check.sh && uv run --locked pytest'
```

`crates/check.sh` checks formatting and lints, runs the Rust tests of `crates/pf-fastwork-core` with and without the `aws-lc` feature and, on x86_64 Linux, once more under `qemu-x86_64 -cpu max` so the SHA-NI code paths are exercised. Emulation proves correctness only, never speed.

| Path | Role |
|---|---|
| `crates/pf-fastwork-core/src/resumable_sha256.rs` | domain: SHA-256 state (eight words, byte count, pending block), stock checkpoint encoding `>Q8I` |
| `crates/pf-fastwork-core/src/ports.rs` | ports: SHA-256 block compression, one-shot SHA-256, one-shot SHA-1 |
| `crates/pf-fastwork-core/src/adapters/` | `aws_lc` (feature `aws-lc`, default) and `rust_crypto` (sha2 and sha1 crates), listed by preference in `mod.rs` |
| `crates/pf-fastwork-py/` | PyO3 adapter, built by maturin as `pf_fastwork._native` |
| `python/pf_fastwork/` | Python package |

`pf_fastwork.ResumableSha256` hashes any contiguous buffer in place with the GIL released. `state()` returns the 40 bytes stock stores in its checkpoint and `ResumableSha256.restore(state, expected_bytes)` resumes from them. `pf_fastwork.sha256_backend()` names the backend in use and `sha256_backends()` lists the ones built in; `ResumableSha256("rust-crypto")` selects one by name.

The test that hashes 5 GiB against stock is deselected by default:

```
nix-shell --run 'uv run --locked pytest -m slow'
```

Throughput of the class against `hashlib` and stock, one and two threads:

```
nix-shell --run 'uv run --locked python bench/resumable_sha256.py'
```

## Benchmark

One command sets up the data, starts a local nginx as a stand-in for Hugging Face, runs every variant several
times, prints a table and stops nginx again, also when a run fails or the harness is interrupted:

```
nix-shell --run 'python3 bench/all.py'
```

The default run takes about 15 minutes and needs 5 GiB of disk. It never contacts pirateface.co: every worker
runs with `PF_API` pointed at a dead loopback port, without a token or account key, and only uses the
fetch and hash path with a fake lease. `bench.py` and `bench_fast.py` refuse to start outside that sandbox.
Workers get a fixed environment: only the variables listed in `bench/isolation.py` are taken from the calling
shell, so proxy settings, `PF_*` and `BENCH_*` variables cannot change the numbers.

What it prints:

- a header with CPU model, SHA-NI, AVX2, virtualization (WSL2 or another hypervisor), kernel, Python, OpenSSL
  and package versions and the load average; a feature that cannot be read is reported as unknown, not as no,
- a Markdown table with one row per job, variant and metric: runs, median MB/s, min, max, spread
  (`(max - min) / median`), median CPU seconds, whether the v1 infohash equals stock, CPU model and SHA-NI,
- the same rows as JSON lines, ready to paste into an issue,
- the path of `results.jsonl`, which also holds every single run.

It exits with 1 when a run failed, when a variant produced a different torrent than stock, or when a torrent
could not be checked at all. The local jobs are seeded, so their stock v1 infohashes are pinned in
`bench/jobs.py`; a run without any stock row is still compared with the pin. A Hugging Face job has no pin and
needs a stock row in the same run.

A harness stopped by SIGTERM, SIGHUP, SIGQUIT or Ctrl-C stops nginx and the running worker. On Linux both
also end when the harness is killed outright.

### Jobs

| Job | Content | Selected by |
|---|---|---|
| `model` | `a.bin` 3 GiB and `b.bin` 1 GiB, the job behind the numbers in issue #12 | default |
| `small` | 320 files under 1 MiB in nested folders, including empty and block and piece edge sizes | default |
| `huge` | one file of 20 GiB or more | `--huge`, size with `--huge-gib` |
| `hf` | a real public model repo, pinned to its commit | `--hf-repo ORG/NAME` |

File contents are generated from a fixed seed, so the infohash of a local job is the same on every machine.
Free disk space is checked before anything is written.

### Variants

`bench/variants.py` holds the variant table; a new implementation is one more `Variant` row. Stock rows are
the reference for the torrent comparison. `python3 bench/all.py --list` prints the names.

- `source ceiling` fetches every byte with 4 plain range requests at a time and hashes nothing. A variant that
  comes close to it is limited by nginx, the disk or the network, not by its own code. When a job is larger
  than the available RAM the output carries a warning, because nginx then reads from disk.
- The `tqdm to /dev/null` rows add a tqdm bar that writes to /dev/null. This is not the stock progress bar,
  which only draws on a terminal.
- Each round starts one variant later than the round before, so no variant always runs first or last.

### Options

| Option | Meaning |
|---|---|
| `--runs N` | runs per variant, default 3; variants are interleaved round by round |
| `--jobs model,small` | local jobs to run; `none` for no local job |
| `--variants PART,...` | only variants whose name contains a part or matches a glob |
| `--huge`, `--huge-gib N` | add the single large file job; about 70 minutes with 3 runs |
| `--hf-repo ORG/NAME`, `--hf-revision REV`, `--hf-max-gib N` | add a job that downloads from huggingface.co, anonymously and read-only |
| `--bench-dir DIR` | data and results, default `~/.cache/pf-fastwork/bench` |
| `--port N` | nginx port on 127.0.0.1, default any free port |
| `--json FILE` | where to append the JSON lines |

Several instances can run next to each other, also on the same bench directory: each picks its own port and
its own `runs/` subdirectory, and data generation is locked. They do disturb each other's numbers.

### Reading the numbers

A speed claim needs the raw output, the CPU model and the SHA-NI line; all three are in the output. The
torrent column compares v1 infohashes only. Byte-identical torrents, sums and block-hash sidecars are the job
of the golden tests.

### Tests and manual runs

```
nix-shell --run 'python3 -m unittest discover -s bench'
```

`bench/setup.sh BENCH_DIR` and `bench/run.sh BENCH_DIR SCRIPT [ARGS...]` remain for single manual runs, for
example under py-spy. Both read the port from `BENCH_PORT`, default 18080. Stop that nginx with
`kill $(cat BENCH_DIR/nginx/nginx.pid)`.

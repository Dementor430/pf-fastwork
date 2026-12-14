#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
: "${OPENSSL_SOURCE:?run through nix-shell from the repository root: nix-shell --run spikes/sha256/reproduce.sh}"
venv="${SHA256_SPIKE_VENV:-$PWD/.venv}"

cargo fmt --check
cargo test --release
echo "SHA-NI code paths under qemu-user -cpu max: correctness only, never speed"
for emulated in $(cargo test --release --no-run 2>&1 | grep -o 'target/release/deps/\(state\|oneshot\|paths\)-[0-9a-f]*'); do
  qemu-x86_64 -cpu max "$emulated" | grep -E '^test result'
done
qemu-x86_64 -cpu max target/release/bench cpu | grep 'runtime detection'
cargo run --release --bin bench
BENCH_LABEL="RUSTFLAGS=-C target-cpu=native" RUSTFLAGS="-C target-cpu=native" \
  cargo run --release --target-dir target/native --bin bench -- stream

uv venv --allow-existing --managed-python -p 3.13 "$venv"
uv pip install --python "$venv/bin/python" pirateface==0.3.0 pytest==9.2.0
env -u CONDA_PREFIX VIRTUAL_ENV="$venv" maturin develop --release --uv
"$venv/bin/python" -m pytest tests -q
"$venv/bin/python" bench_python.py

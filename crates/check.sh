#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

cargo fmt --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo clippy --workspace --all-targets --locked --no-default-features -- -D warnings
cargo test -p pf-fastwork-core --release --locked
cargo test -p pf-fastwork-core --release --locked --no-default-features
cargo build -p pf-fastwork-py --release --locked
cargo build -p pf-fastwork-py --release --locked --no-default-features

if cargo tree -p pf-fastwork-py --locked --no-default-features --edges normal,build | grep aws-lc; then
  echo "pf-fastwork-py --no-default-features must not depend on aws-lc" >&2
  exit 1
fi
cargo tree -p pf-fastwork-py --locked --edges normal | grep -q aws-lc-sys

if [ "$(uname -sm)" = "Linux x86_64" ]; then
  echo "SHA-NI code paths under qemu-user -cpu max: correctness only, never speed"
  CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER="qemu-x86_64 -cpu max" PF_EXPECT_SHA_EXTENSION=1 \
    cargo test -p pf-fastwork-core --release --locked
fi

#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

cargo fmt --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test -p pf-fastwork-core --release --locked
cargo test -p pf-fastwork-core --release --locked --no-default-features

if [ "$(uname -sm)" = "Linux x86_64" ]; then
  echo "SHA-NI code paths under qemu-user -cpu max: correctness only, never speed"
  CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER="qemu-x86_64 -cpu max" PF_EXPECT_SHA_EXTENSION=1 \
    cargo test -p pf-fastwork-core --release --locked
fi

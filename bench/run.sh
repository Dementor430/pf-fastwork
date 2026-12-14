#!/usr/bin/env bash
set -euo pipefail

here="$(dirname "$(realpath "$0")")"
root="$(realpath -m "${1:?usage: run.sh BENCH_DIR SCRIPT [ARGS...]}")"
shift
unset PIRATEFACE_KEY PF_NO_BLOCK_PROOFS PF_DISABLE
export XDG_CONFIG_HOME="$root/config"
export PF_CACHE="$root/cache"
export PIRATEFACE_SEEDS="$root/seeds"
export PF_API="http://127.0.0.1:9"
export HF_ENDPOINT="http://127.0.0.1:${BENCH_PORT:-18080}"
export HF_TOKEN=""
exec uv run --no-project --managed-python -p 3.13 --with-requirements "$here/requirements.txt" python "$@"

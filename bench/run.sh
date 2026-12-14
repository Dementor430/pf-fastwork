#!/usr/bin/env bash
set -euo pipefail

root="$(realpath -m "${1:?usage: run.sh BENCH_DIR SCRIPT [ARGS...]}")"
shift
export XDG_CONFIG_HOME="$root/config"
export HF_ENDPOINT="http://127.0.0.1:18080"
export HF_TOKEN=""
exec uv run --no-project --managed-python -p 3.13 --with pirateface==0.3.0 python "$@"

#!/usr/bin/env bash
set -euo pipefail

here="$(dirname "$(realpath "$0")")"
root="$(realpath -m "${1:?usage: run.sh BENCH_DIR SCRIPT [ARGS...]}")"
shift
kept=()
for name in PATH HOME USER LOGNAME LANG LC_ALL TMPDIR XDG_CACHE_HOME XDG_DATA_HOME UV_CACHE_DIR UV_PYTHON_INSTALL_DIR \
  SSL_CERT_FILE SSL_CERT_DIR NIX_SSL_CERT_FILE BENCH_JOB BENCH_TQDM; do
  if [ -n "${!name+set}" ]; then kept+=("$name=${!name}"); fi
done
exec env -i "${kept[@]}" \
  BENCH_SANDBOX="$root" \
  XDG_CONFIG_HOME="$root/config" \
  PF_CACHE="$root/cache" \
  PIRATEFACE_SEEDS="$root/seeds" \
  PF_API="http://127.0.0.1:9" \
  HF_ENDPOINT="http://127.0.0.1:${BENCH_PORT:-18080}" \
  HF_TOKEN="" \
  uv run --no-project --managed-python -p 3.13 --with-requirements "$here/requirements.txt" python "$@"

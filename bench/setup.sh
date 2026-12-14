#!/usr/bin/env bash
set -euo pipefail

root="$(realpath -m "${1:?usage: setup.sh BENCH_DIR}")"
port="${BENCH_PORT:-18080}"
model="$root/web/org/model/resolve/rev0"
small="$root/web/org/small/resolve/rev0"
mkdir -p "$model" "$small/sub" "$root/nginx" "$root/config"

[ -f "$model/a.bin" ] || head -c 3G /dev/urandom > "$model/a.bin"
[ -f "$model/b.bin" ] || head -c 1G /dev/urandom > "$model/b.bin"
: > "$small/empty.bin"
[ -f "$small/tiny.txt" ] || head -c 100 /dev/urandom > "$small/tiny.txt"
[ -f "$small/exact.bin" ] || head -c 262144 /dev/urandom > "$small/exact.bin"
[ -f "$small/big.bin" ] || head -c 5242999 /dev/urandom > "$small/big.bin"
[ -f "$small/sub/mid.bin" ] || head -c 49152 /dev/urandom > "$small/sub/mid.bin"

cat > "$root/nginx/nginx.conf" <<EOF
pid $root/nginx/nginx.pid;
error_log $root/nginx/error.log;
worker_processes 4;
events { worker_connections 256; }
http {
  access_log off;
  sendfile on;
  client_body_temp_path $root/nginx/body;
  proxy_temp_path $root/nginx/proxy;
  fastcgi_temp_path $root/nginx/fcgi;
  uwsgi_temp_path $root/nginx/uwsgi;
  scgi_temp_path $root/nginx/scgi;
  server { listen 127.0.0.1:$port; root $root/web; }
}
EOF

nginx -c "$root/nginx/nginx.conf" -e "$root/nginx/error.log"
echo "nginx serves $root/web on 127.0.0.1:$port; stop it with: kill \$(cat $root/nginx/nginx.pid)"

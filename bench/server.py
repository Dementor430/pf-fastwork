import socket
import subprocess
import time
from pathlib import Path

import lifetime

HOST = "127.0.0.1"
START_TIMEOUT = 15
STOP_TIMEOUT = 10


class ServerError(Exception):
    pass


def config(nginx_dir, web_root, port):
    return f"""daemon off;
pid "{nginx_dir}/nginx.pid";
error_log "{nginx_dir}/error.log";
worker_processes 4;
events {{ worker_connections 256; }}
http {{
  access_log off;
  sendfile on;
  client_body_temp_path "{nginx_dir}/body";
  proxy_temp_path "{nginx_dir}/proxy";
  fastcgi_temp_path "{nginx_dir}/fcgi";
  uwsgi_temp_path "{nginx_dir}/uwsgi";
  scgi_temp_path "{nginx_dir}/scgi";
  server {{ listen {HOST}:{port}; root "{web_root}"; }}
}}
"""


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def in_use(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((HOST, port)) == 0


class Nginx:
    def __init__(self, nginx_dir, web_root, port):
        self._dir, self._web_root, self.port = Path(nginx_dir), Path(web_root), port
        self._process = None

    @property
    def endpoint(self):
        return f"http://{HOST}:{self.port}"

    def __enter__(self):
        if in_use(self.port):
            raise ServerError(f"port {self.port} on {HOST} is already in use; pick another with --port")
        self._dir.mkdir(parents=True, exist_ok=True)
        conf = self._dir / "nginx.conf"
        conf.write_text(config(self._dir, self._web_root, self.port))
        self._process = subprocess.Popen(
            ["nginx", "-c", str(conf), "-e", str(self._dir / "error.log")],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            preexec_fn=lifetime.die_with_parent,
        )
        try:
            self._wait_until_listening()
        except BaseException:
            self.__exit__()
            raise
        return self

    def _wait_until_listening(self):
        deadline = time.monotonic() + START_TIMEOUT
        while not in_use(self.port):
            if self._process.poll() is not None or time.monotonic() > deadline:
                log = self._dir / "error.log"
                raise ServerError(f"nginx did not start on port {self.port}: {log.read_text() if log.exists() else ''}")
            time.sleep(0.05)

    def __exit__(self, *exc):
        if self._process is None:
            return
        self._process.terminate()
        try:
            self._process.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._process = None

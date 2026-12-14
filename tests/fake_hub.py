import http.server
import re
import threading
import urllib.parse

CDN_PREFIX = "/cdn"
_RANGE = re.compile(r"bytes=(\d+)-(\d+)")


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


class FakeHub:
    def __init__(self):
        self._files = {}
        self._redirect_to_cdn = False
        self._lock = threading.Lock()
        self.served_ranges = []
        self._server = _Server(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, name="fake-hub", daemon=True)
        self._thread.start()

    @property
    def endpoint(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def publish(self, repo, revision, contents, redirect_to_cdn=False):
        self._files = {f"/{repo}/resolve/{revision}/{path}": data for path, data in contents.items()}
        self._redirect_to_cdn = redirect_to_cdn
        self.served_ranges = []

    def close(self):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def _record(self, path, start, end):
        with self._lock:
            self.served_ranges.append((path, start, end))

    def _handler(self):
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                on_cdn = path.startswith(CDN_PREFIX + "/")
                if hub._redirect_to_cdn and not on_cdn:
                    self._reply(302, {"Location": CDN_PREFIX + self.path})
                    return
                data = hub._files.get(path.removeprefix(CDN_PREFIX) if on_cdn else path)
                if data is None:
                    self._reply(404, {})
                    return
                requested = _RANGE.fullmatch(self.headers.get("Range", ""))
                if requested is None:
                    self._reply(200, {}, data)
                    return
                start, end = int(requested[1]), min(int(requested[2]), len(data) - 1)
                if start > end:
                    self._reply(416, {"Content-Range": f"bytes */{len(data)}"})
                    return
                hub._record(path, start, end)
                self._reply(
                    206,
                    {"Content-Range": f"bytes {start}-{end}/{len(data)}"},
                    memoryview(data)[start : end + 1],
                )

            def _reply(self, status, headers, body=b""):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        return Handler

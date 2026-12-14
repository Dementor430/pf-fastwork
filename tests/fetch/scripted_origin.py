import dataclasses
import http.server
import re
import threading
import urllib.parse

REPO = "org/repo"
REVISION = "rev"
CDN_PREFIX = "/cdn"
MIRROR_PREFIX = "/mirror"
HUB = "hub"
CDN = "cdn"
_RANGE = re.compile(r"bytes=(\d+)-(\d+)")


@dataclasses.dataclass(frozen=True)
class Seen:
    role: str
    path: str
    query: str
    start: int | None
    end: int | None
    headers: dict
    connection: int


@dataclasses.dataclass
class _Fault:
    action: object
    remaining: int | None
    role: str | None
    start: int | None

    def matches(self, seen):
        return (
            self.remaining != 0
            and self.role in (None, seen.role)
            and self.start in (None, seen.start)
        )


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request, client_address):
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.connection_number = self.server.origin.accepted(self.server.role)

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.origin.handle(self)


def reply(handler, status, headers=None, body=b"", declared_length=None):
    handler.send_response(status)
    for name, value in (headers or {}).items():
        handler.send_header(name, value)
    handler.send_header("Content-Length", str(len(body) if declared_length is None else declared_length))
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        handler.close_connection = True


def respond(status, headers=None, body=b""):
    return lambda handler, origin, seen: reply(handler, status, headers, body)


def whole_file_without_range():
    return lambda handler, origin, seen: reply(handler, 200, {}, origin.data(seen))


def shifted_range(by=1):
    def act(handler, origin, seen):
        data = origin.data(seen)
        end = min(seen.end, len(data) - 1)
        reply(handler, 206, {"Content-Range": f"bytes {seen.start + by}-{end + by}/{len(data)}"}, data[seen.start : end + 1])

    return act


def without_content_range():
    def act(handler, origin, seen):
        data = origin.data(seen)
        reply(handler, 206, {}, data[seen.start : min(seen.end, len(data) - 1) + 1])

    return act


def cut_body(after):
    def act(handler, origin, seen):
        data = origin.data(seen)
        end = min(seen.end, len(data) - 1)
        body = data[seen.start : end + 1]
        headers = {"Content-Range": f"bytes {seen.start}-{end}/{len(data)}"}
        reply(handler, 206, headers, body[:after], declared_length=len(body))
        handler.close_connection = True

    return act


def surplus_body(extra):
    def act(handler, origin, seen):
        data = origin.data(seen)
        end = min(seen.end, len(data) - 1)
        headers = {"Content-Range": f"bytes {seen.start}-{end}/{len(data)}"}
        reply(handler, 206, headers, data[seen.start : end + 1] + bytes(extra))
        handler.close_connection = True

    return act


def hang_up():
    def act(handler, origin, seen):
        handler.close_connection = True

    return act


def stall(seconds):
    def act(handler, origin, seen):
        origin.released.wait(seconds)
        origin.serve(handler, seen)

    return act


def stall_body(seconds, after=0):
    def act(handler, origin, seen):
        data = origin.data(seen)
        end = min(seen.end, len(data) - 1)
        body = data[seen.start : end + 1]
        headers = {"Content-Range": f"bytes {seen.start}-{end}/{len(data)}"}
        reply(handler, 206, headers, body[:after], declared_length=len(body))
        handler.wfile.flush()
        origin.released.wait(seconds)
        handler.close_connection = True

    return act


def then_close_silently():
    def act(handler, origin, seen):
        origin.serve(handler, seen)
        handler.close_connection = True

    return act


class ScriptedOrigin:
    def __init__(self):
        self.files = {}
        self.redirect = None
        self.link = 0
        self.requests = []
        self.connections = {HUB: 0, CDN: 0}
        self.released = threading.Event()
        self._faults = []
        self._lock = threading.Lock()
        self._servers = {role: self._start(role) for role in (HUB, CDN)}

    def _start(self, role):
        server = _Server(("127.0.0.1", 0), _Handler)
        server.origin, server.role = self, role
        threading.Thread(target=server.serve_forever, args=(0.01,), name=f"scripted-{role}", daemon=True).start()
        return server

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.released.set()
        for server in self._servers.values():
            server.shutdown()
            server.server_close()

    def _endpoint(self, role):
        return f"http://127.0.0.1:{self._servers[role].server_address[1]}"

    @property
    def hub_endpoint(self):
        return self._endpoint(HUB)

    @property
    def cdn_endpoint(self):
        return self._endpoint(CDN)

    def publish(self, contents, redirect=None):
        self.files = {f"/{REPO}/resolve/{REVISION}/{path}": data for path, data in contents.items()}
        self.redirect = redirect
        self.forget()

    def forget(self):
        with self._lock:
            self.requests = []
            self.connections = {HUB: 0, CDN: 0}
            self._faults = []

    def expire_links(self):
        self.link += 1

    def inject(self, action, times=1, role=None, start=None):
        with self._lock:
            self._faults.append(_Fault(action, times, role, start))

    def accepted(self, role):
        with self._lock:
            self.connections[role] += 1
            return self.connections[role]

    def seen(self, role=None, path=None):
        with self._lock:
            return [
                r for r in self.requests
                if role in (None, r.role) and (path is None or r.path.endswith("/" + path))
            ]

    def data(self, seen):
        return self.files.get(seen.path.removeprefix(CDN_PREFIX).removeprefix(MIRROR_PREFIX))

    def _take_fault(self, seen):
        for fault in self._faults:
            if fault.matches(seen):
                if fault.remaining is not None:
                    fault.remaining -= 1
                return fault.action
        return None

    def handle(self, handler):
        parts = urllib.parse.urlsplit(handler.path)
        requested = _RANGE.fullmatch(handler.headers.get("Range", ""))
        seen = Seen(
            handler.server.role,
            urllib.parse.unquote(parts.path),
            parts.query,
            int(requested[1]) if requested else None,
            int(requested[2]) if requested else None,
            {name.lower(): value for name, value in handler.headers.items()},
            handler.connection_number,
        )
        with self._lock:
            self.requests.append(seen)
            fault = None if self._redirects(seen) else self._take_fault(seen)
        if fault is not None:
            fault(handler, self, seen)
        else:
            self.serve(handler, seen)

    def _redirects(self, seen):
        if seen.role != HUB or seen.path.startswith(MIRROR_PREFIX):
            return False
        return self.redirect is not None

    def serve(self, handler, seen):
        quoted = urllib.parse.quote(seen.path)
        if self._redirects(seen) and self.redirect == CDN:
            reply(handler, 302, {"Location": f"{self.cdn_endpoint}{CDN_PREFIX}{quoted}?link={self.link}"})
            return
        if self._redirects(seen):
            reply(handler, 302, {"Location": f"{MIRROR_PREFIX}{quoted}"})
            return
        if seen.role == CDN and seen.query != f"link={self.link}":
            reply(handler, 403, {}, b"expired")
            return
        data = self.data(seen)
        if data is None:
            reply(handler, 404)
            return
        if seen.start is None:
            reply(handler, 200, {}, data)
            return
        if seen.start >= len(data):
            reply(handler, 416, {"Content-Range": f"bytes */{len(data)}"})
            return
        end = min(seen.end, len(data) - 1)
        reply(handler, 206, {"Content-Range": f"bytes {seen.start}-{end}/{len(data)}"}, data[seen.start : end + 1])

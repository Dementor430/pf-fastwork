import contextlib
import http.client
import socket
import string
import threading
import urllib.error
import urllib.parse
import urllib.request

from pirateface._internal import http as stock_http

REDIRECT_STATUSES = (301, 302, 303, 307, 308)
REDIRECT_SCHEMES = ("http", "https", "ftp", "")
MAX_REPEATS = urllib.request.HTTPRedirectHandler.max_repeats
MAX_REDIRECTIONS = urllib.request.HTTPRedirectHandler.max_redirections
LOOP_MESSAGE = urllib.request.HTTPRedirectHandler.inf_msg
CONNECTION_CLASSES = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}
DISCARD_LIMIT = 1 << 16
TRANSFER_ERRORS = (OSError, http.client.HTTPException)


def stock_proxies():
    opener = stock_http._OPENERS[stock_http.SAME_HOST_AUTH]
    handlers = (handler for handler in opener.handlers if isinstance(handler, urllib.request.ProxyHandler))
    return next((handler.proxies for handler in handlers), {})


def goes_through_proxy(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme in stock_proxies() and not urllib.request.proxy_bypass(parts.netloc)


def _timed_out(error):
    return isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError)


def _same_host(first, second):
    return urllib.parse.urlsplit(first)[:2] == urllib.parse.urlsplit(second)[:2]


def _http_error(url, raw, message):
    return urllib.error.HTTPError(url, raw.status, message, raw.headers, None)


def _redirect_target(url, raw, visited):
    if raw.status not in REDIRECT_STATUSES:
        return None
    if "location" in raw.headers:
        location = raw.headers["location"]
    elif "uri" in raw.headers:
        location = raw.headers["uri"]
    else:
        return None
    parts = urllib.parse.urlparse(location)
    if parts.scheme not in REDIRECT_SCHEMES:
        raise _http_error(location, raw, f"{raw.reason} - Redirection to url '{location}' is not allowed")
    if not parts.path and parts.netloc:
        parts = parts._replace(path="/")
    quoted = urllib.parse.quote(urllib.parse.urlunparse(parts), encoding="iso-8859-1", safe=string.punctuation)
    target = urllib.parse.urljoin(url, quoted).replace(" ", "%20")
    if visited.get(target, 0) >= MAX_REPEATS or len(visited) >= MAX_REDIRECTIONS:
        raise _http_error(url, raw, LOOP_MESSAGE + raw.reason)
    visited[target] = visited.get(target, 0) + 1
    return target


def _send(connection, selector, headers):
    try:
        try:
            connection.request("GET", selector, headers=headers)
        except OSError as error:
            raise urllib.error.URLError(error)
        return connection.getresponse()
    except BaseException:
        connection.close()
        raise


class Response:
    def __init__(self, raw, url, connection=None):
        self._raw, self._url, self._connection = raw, url, connection
        self.status, self.headers = raw.status, raw.headers

    def geturl(self):
        return self._url

    def readinto(self, view):
        return self._raw.readinto(view)

    def has_more(self):
        if self._raw.isclosed():
            return False
        if self._raw.length:
            return True
        try:
            return bool(self._raw.read(1))
        except TRANSFER_ERRORS:
            return False

    def close(self):
        if self._connection is not None and not self._raw.isclosed():
            self._connection.close()
        self._raw.close()


class KeepAliveTransport:
    def __init__(self, reuse_connections=True):
        self._reuse_connections = reuse_connections
        self._thread = threading.local()
        self._connections, self._interrupted = [], False
        self._lock = threading.Lock()

    def open(self, url, headers, timeout):
        if "User-Agent" not in headers:
            headers = {"User-Agent": stock_http.user_agent(), **headers}
        visited = {}
        while True:
            parts = urllib.parse.urlsplit(url)
            if parts.scheme not in CONNECTION_CLASSES or goes_through_proxy(url):
                raw = stock_http.open_request(url, timeout, headers=headers, policy=stock_http.SAME_HOST_AUTH)
                return Response(raw, raw.geturl())
            connection, raw = self._exchange(parts, headers, timeout)
            if 200 <= raw.status < 300:
                return Response(raw, url, connection)
            try:
                target = _redirect_target(url, raw, visited)
                if target is None:
                    raise _http_error(url, raw, raw.reason)
            finally:
                self._discard_body(connection, raw)
            if not _same_host(url, target):
                headers = {name: value for name, value in headers.items() if name.lower() != "authorization"}
            url = target

    def interrupt(self):
        with self._lock:
            self._interrupted = True
            connections = list(self._connections)
        for connection in connections:
            sock = connection.sock
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

    def close(self):
        with self._lock:
            connections, self._connections = self._connections, []
        for connection in connections:
            connection.close()

    def _connection(self, parts):
        cached = self._thread.__dict__.setdefault("connections", {})
        key = (parts.scheme, parts.netloc)
        if key not in cached:
            cached[key] = CONNECTION_CLASSES[parts.scheme](parts.netloc)
            with self._lock:
                self._connections.append(cached[key])
        return cached[key]

    def _exchange(self, parts, headers, timeout):
        if self._interrupted:
            raise urllib.error.URLError("the fetcher is closed")
        connection = self._connection(parts)
        selector = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if not self._reuse_connections:
            connection.close()
        reused = connection.sock is not None
        connection.timeout = timeout
        if reused:
            connection.sock.settimeout(timeout)
            try:
                return connection, _send(connection, selector, headers)
            except TRANSFER_ERRORS as error:
                if self._interrupted or _timed_out(error):
                    raise
        return connection, _send(connection, selector, headers)

    def _discard_body(self, connection, raw):
        try:
            raw.read(DISCARD_LIMIT)
        except TRANSFER_ERRORS:
            pass
        if not raw.isclosed():
            connection.close()
        raw.close()

import collections
import concurrent.futures
import contextlib
import http.client
import threading
import urllib.error
import urllib.parse

from pirateface.seed import hub
from pirateface.work import source
from pirateface.work.errors import WorkError, WorkUnreachable

from pf_fastwork.fetch.pool import BufferPool, PooledSpan
from pf_fastwork.fetch.ports import DEFAULT_HELD_SPANS, DEFAULT_SPAN
from pf_fastwork.fetch.transport import TRANSFER_ERRORS, KeepAliveTransport


def _wait_unless_stopped(stop, seconds):
    return stop.wait(seconds)


def _read_into(response, view):
    try:
        return response.readinto(view), None
    except TRANSFER_ERRORS as error:
        return 0, error


def _release_when_fetched(future):
    if not future.cancelled() and future.exception() is None:
        future.result().release()


class HttpFetcher:
    def __init__(
        self,
        connections=source.CONNECTIONS,
        span=DEFAULT_SPAN,
        *,
        held_spans=DEFAULT_HELD_SPANS,
        rate_limiter=None,
        on_read=None,
        reuse_connections=True,
        wait=_wait_unless_stopped,
    ):
        for name, value in (("connections", connections), ("span", span), ("held_spans", held_spans)):
            if value < 1:
                raise ValueError(f"{name} must be at least 1, not {value}")
        self.connections, self.span = connections, span
        self.rate_limiter, self.on_read, self.wait = rate_limiter, on_read, wait
        self.transport = KeepAliveTransport(reuse_connections)
        self.buffers = BufferPool(span, connections + held_spans, on_release=self._replan)
        self.executor = concurrent.futures.ThreadPoolExecutor(connections, thread_name_prefix="pf-fetch")
        self.progress = threading.Condition()
        self.unfinished = collections.deque()
        self.ahead, self.closed = 0, False
        self._hub_headers = None

    @property
    def spans_alive(self):
        return self.buffers.alive

    def open(self, file):
        quoted = f"{urllib.parse.quote(file.revision)}/{urllib.parse.quote(file.path)}"
        url = f"{source.HF}/{file.repo}/resolve/{quoted}"
        if self._hub_headers is None:
            self._hub_headers = hub.headers()
        return self.open_url(url, self._hub_headers, file.path, file.expected_size, file.offset)

    def open_url(self, url, headers, path, expected_size=None, offset=0):
        opened = _HttpSpanSource(self, url, headers, path, expected_size, offset)
        with self.progress:
            if self.closed:
                raise RuntimeError("the fetcher is closed")
            self.unfinished.append(opened)
            self.plan()
        return opened

    def plan(self):
        while self.ahead < self.connections and not self.closed:
            planning = next((opened for opened in self.unfinished if not opened.fully_planned), None)
            if planning is None or not planning.can_plan:
                return
            buffer = self.buffers.try_acquire()
            if buffer is None:
                return
            planning.plan_next(buffer)
            self.ahead += 1

    def _replan(self):
        with self.progress:
            self.plan()
            self.progress.notify_all()

    def close(self):
        with self.progress:
            if self.closed:
                return
            self.closed = True
            for opened in self.unfinished:
                opened.stop.set()
            self.progress.notify_all()
        self.transport.interrupt()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.transport.close()
        self.buffers.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _HttpSpanSource:
    def __init__(self, fetcher, url, headers, path, expected_size, offset):
        self._fetcher = fetcher
        self.url, self.headers, self.path = url, headers, path
        self.expected, self.size = expected_size, offset
        self.length = expected_size if expected_size is not None and offset >= expected_size else None
        self.stop = threading.Event()
        self._direct = (url, headers)
        self._next_start, self._first_planned = offset, False
        self._presumed_single_span = expected_size is not None and offset + fetcher.span >= expected_size
        self._planned = collections.deque()
        self._error, self._failed, self._retired, self._closed = None, False, False, False

    @property
    def can_plan(self):
        if self.length is None:
            return not self._first_planned
        return self._next_start < self.length

    @property
    def fully_planned(self):
        if self._retired or self._failed:
            return True
        if self.length is None:
            return self._first_planned and self._presumed_single_span
        return self._next_start >= self.length

    def plan_next(self, buffer):
        start = self._next_start
        end = None if self.length is None else min(start + self._fetcher.span, self.length) - 1
        self._first_planned, self._next_start = True, start + self._fetcher.span
        self._planned.append((self._fetcher.executor.submit(self._fetch, start, end, buffer), buffer))

    def __iter__(self):
        return self

    def __next__(self):
        if self._error is not None:
            raise self._error
        future = self._take()
        if future is None:
            self._finish()
            raise StopIteration
        try:
            span = future.result()
        except concurrent.futures.CancelledError:
            self._error = source._Stopped()
            raise self._error from None
        except Exception as error:
            self._error = error
            raise
        self.size += len(span.data)
        if self._fetcher.on_read is not None:
            self._fetcher.on_read(len(span.data))
        return span

    def close(self):
        fetcher = self._fetcher
        self.stop.set()
        with fetcher.progress:
            self._closed = True
            self._retire()
            abandoned, self._planned = self._planned, collections.deque()
            fetcher.ahead -= len(abandoned)
            for future, buffer in abandoned:
                if future.cancel():
                    fetcher.buffers.release(buffer)
                else:
                    future.add_done_callback(_release_when_fetched)
            fetcher.plan()
            fetcher.progress.notify_all()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _retire(self):
        self._retired = True
        with contextlib.suppress(ValueError):
            self._fetcher.unfinished.remove(self)

    def _take(self):
        fetcher = self._fetcher
        with fetcher.progress:
            while True:
                if self._closed or fetcher.closed:
                    raise source._Stopped
                if self._retired:
                    return None
                if fetcher.unfinished[0] is not self:
                    raise RuntimeError("span sources must be consumed in the order they were opened")
                fetcher.plan()
                if self._planned:
                    fetcher.ahead -= 1
                    future, _ = self._planned.popleft()
                    fetcher.plan()
                    return future
                if self.fully_planned:
                    self._retire()
                    fetcher.plan()
                    return None
                fetcher.progress.wait()

    def _finish(self):
        if self.expected is not None and self.size < self.expected:
            raise WorkError(
                f"{self.path}: short read from Hugging Face: expected {self.expected} bytes, got {self.size}"
            )

    def _fetch(self, start, end, buffer):
        try:
            return self._filled(start, end, buffer)
        except BaseException:
            with self._fetcher.progress:
                self._failed = True
            self._fetcher.buffers.release(buffer)
            raise

    def _filled(self, start, end, buffer):
        view = memoryview(buffer)
        filled, drops, response = 0, 0, None
        try:
            while end is None or start + filled <= end:
                if self.stop.is_set():
                    raise source._Stopped
                if response is None and end is None:
                    response, end = self._resolve(start)
                elif response is None:
                    response = self._connect(start + filled, end)
                room = min(end - start + 1, filled + source.CHUNK)
                count, error = _read_into(response, view[filled:room])
                if count:
                    filled, drops = filled + count, 0
                    self._throttle(count)
                    continue
                drops += 1
                response.close()
                response = None
                self._after_drop(drops, error)
            if response.has_more():
                raise WorkError(f"{self.path}: Hugging Face returned an unexpected download range")
        finally:
            if response is not None:
                response.close()
        return PooledSpan(start, buffer, filled, self._fetcher.buffers)

    def _resolve(self, start):
        end = start + self._fetcher.span - 1
        response, total = self._open(self.url, self.headers, start, end, source.TIMEOUT)
        if self.expected is not None and total > self.expected:
            response.close()
            raise WorkError(f"{self.path} is {total} bytes from Hugging Face, not {self.expected}.")
        self._direct = source._direct(self.url, response, self.headers)
        with self._fetcher.progress:
            self.length = total
            self._fetcher.plan()
            self._fetcher.progress.notify_all()
        return response, min(end, total - 1)

    def _connect(self, start, end):
        url, headers = self._direct
        if url != self.url:
            with contextlib.suppress(source._Refused):
                return self._open(url, headers, start, end, source.CDN_TIMEOUT)[0]
        response, _ = self._open(self.url, self.headers, start, end, source.TIMEOUT)
        self._direct = source._direct(self.url, response, self.headers)
        return response

    def _open(self, url, headers, start, end, timeout):
        headers = headers | {"Range": f"bytes={start}-{end}"}
        for attempt in range(source.ATTEMPTS):
            try:
                return self._open_once(url, headers, start, end, timeout)
            except (urllib.error.URLError, TimeoutError) as error:
                last = error
                delay = source._retry_delay(error, attempt, self.path)
                if attempt < source.ATTEMPTS - 1:
                    self._pause(delay)
        raise source._gave_up(self.path, last) from last

    def _open_once(self, url, headers, start, end, timeout):
        response = self._fetcher.transport.open(url, headers, timeout)
        try:
            return response, source._checked(response, self.path, start, end)
        except WorkError:
            response.close()
            raise

    def _pause(self, seconds):
        if self.stop.is_set() or self._fetcher.wait(self.stop, seconds):
            raise source._Stopped

    def _throttle(self, count):
        if self._fetcher.rate_limiter is not None:
            self._fetcher.rate_limiter.wait(count)

    def _after_drop(self, drops, error):
        if drops > source.ATTEMPTS:
            raise WorkUnreachable(
                f"{self.path}: the connection to Hugging Face kept dropping ({error or 'ended early'})"
            )
        if not isinstance(error, TimeoutError):
            self._pause(source._backoff(drops))

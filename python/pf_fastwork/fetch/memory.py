from pf_fastwork.fetch.pool import BufferPool, PooledSpan
from pf_fastwork.fetch.ports import DEFAULT_HELD_SPANS, DEFAULT_SPAN


class TooManySpansHeld(Exception):
    pass


class MemoryFetcher:
    def __init__(self, contents, span=DEFAULT_SPAN, *, held_spans=DEFAULT_HELD_SPANS):
        self._contents, self._span, self._held_spans = dict(contents), span, held_spans
        self._buffers = BufferPool(span, held_spans)

    def open(self, file):
        return _MemorySpanSource(file, self._contents[file.path], self._span, self._held_spans, self._buffers)

    def close(self):
        self._buffers.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _MemorySpanSource:
    def __init__(self, file, content, span, held_spans, buffers):
        self.path, self.length, self.size = file.path, len(content), file.offset
        self._content, self._span, self._held_spans, self._buffers = content, span, held_spans, buffers

    def __iter__(self):
        return self

    def __next__(self):
        if self.size >= self.length:
            raise StopIteration
        buffer = self._buffers.try_acquire()
        if buffer is None:
            raise TooManySpansHeld(f"{self.path}: the consumer holds {self._held_spans} spans without releasing one")
        part = self._content[self.size : self.size + self._span]
        buffer[: len(part)] = part
        span = PooledSpan(self.size, buffer, len(part), self._buffers)
        self.size += len(part)
        return span

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

import threading


class PoolClosed(Exception):
    pass


class BufferPool:
    def __init__(self, buffer_size, capacity, on_release=None):
        self._buffer_size, self._capacity, self._on_release = buffer_size, capacity, on_release
        self._free, self._created, self._closed = [], 0, False
        self._lock = threading.Lock()

    @property
    def alive(self):
        with self._lock:
            return self._created - len(self._free)

    def try_acquire(self):
        with self._lock:
            if self._closed:
                raise PoolClosed("the buffer pool is closed")
            if self._free:
                return self._free.pop()
            if self._created < self._capacity:
                self._created += 1
                return bytearray(self._buffer_size)
            return None

    def release(self, buffer):
        with self._lock:
            self._free.append(buffer)
        if self._on_release is not None:
            self._on_release()

    def close(self):
        with self._lock:
            self._closed = True
            self._created -= len(self._free)
            self._free.clear()


class PooledSpan:
    def __init__(self, offset, buffer, length, pool):
        self.offset = offset
        self.data = memoryview(buffer)[:length]
        self._buffer, self._pool = buffer, pool

    def release(self):
        if self._buffer is None:
            return
        self.data.release()
        buffer, self._buffer = self._buffer, None
        self._pool.release(buffer)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()

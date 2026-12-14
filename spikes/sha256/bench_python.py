import hashlib
import threading
import time

import resumablesha256
import sha256_spike

MIB = 1 << 20
DATA = bytearray(256 * MIB)
with open("/dev/urandom", "rb") as random:
    random.readinto(DATA)
VIEW = memoryview(DATA)
LARGE_UPDATE = 16 * MIB
SMALL_UPDATE = 16 * 1024
REPEATS = 3


class StockResumable:
    def __init__(self):
        self._hash = resumablesha256.sha256()

    def update(self, data):
        self._hash.update(bytes(data))


def candidates():
    yield "hashlib.sha256 (OpenSSL via CPython)", hashlib.sha256
    yield "resumablesha256 1.0 (stock, copies to bytes)", StockResumable
    for implementation in sha256_spike.implementations():
        yield f"PyO3 {implementation}", lambda implementation=implementation: sha256_spike.Hasher(implementation)
    yield "hashlib.sha1 (OpenSSL via CPython)", hashlib.sha1


def hash_all(make, update_bytes):
    hasher = make()
    for start in range(0, len(VIEW), update_bytes):
        hasher.update(VIEW[start : start + update_bytes])


def fastest(work):
    best = float("inf")
    for _ in range(REPEATS):
        started = time.perf_counter()
        work()
        best = min(best, time.perf_counter() - started)
    return best


def in_two_threads(make):
    threads = [threading.Thread(target=hash_all, args=(make, LARGE_UPDATE)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


print("\n### Through the Python boundary, one thread MB/s and two-thread wall time\n")
print("| implementation | 16 MiB updates | 16 KiB updates | two threads take |")
print("|---|---|---|---|")
for name, make in candidates():
    large = fastest(lambda: hash_all(make, LARGE_UPDATE))
    small = fastest(lambda: hash_all(make, SMALL_UPDATE))
    two = fastest(lambda: in_two_threads(make))
    megabytes = len(DATA) / 1e6
    print(f"| {name} | {megabytes / large:.0f} | {megabytes / small:.0f} | {two / large:.2f}x one |", flush=True)

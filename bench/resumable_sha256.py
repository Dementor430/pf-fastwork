import hashlib
import os
import threading
import time

import resumablesha256

import machine
import pf_fastwork

MIB = 1 << 20
DATA_BYTES = 256 * MIB
LARGE_UPDATE = 16 * MIB
SMALL_UPDATE = 16 * 1024
REPEATS = 5


class StockResumable:
    def __init__(self):
        self._hash = resumablesha256.sha256()

    def update(self, data):
        self._hash.update(bytes(data))


def candidates():
    yield "hashlib.sha256 (OpenSSL via CPython)", hashlib.sha256
    yield "resumablesha256 1.0 (stock, copies to bytes)", StockResumable
    for backend in pf_fastwork.sha256_backends():
        yield f"pf_fastwork ResumableSha256 {backend}", lambda backend=backend: pf_fastwork.ResumableSha256(backend)


def hash_all(make, view, update_bytes):
    hasher = make()
    for start in range(0, len(view), update_bytes):
        hasher.update(view[start : start + update_bytes])


def fastest(work):
    best = float("inf")
    for _ in range(REPEATS):
        started = time.perf_counter()
        work()
        best = min(best, time.perf_counter() - started)
    return best


def in_two_threads(make, view):
    threads = [threading.Thread(target=hash_all, args=(make, view, LARGE_UPDATE)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def main():
    described = machine.describe()
    print(f"CPU: {described['cpu_model']}, {described['logical_cpus']} logical CPUs, {described['virtualization']}")
    print(f"SHA-NI: {machine.label(described['sha_ni'])}, AVX2: {machine.label(described['avx2'])}")
    print(f"default backend: {pf_fastwork.sha256_backend()}, 1-minute load {os.getloadavg()[0]:.1f}")
    print(f"best of {REPEATS} over {DATA_BYTES // MIB} MiB, MB = 10^6 bytes\n")
    view = memoryview(bytearray(os.urandom(DATA_BYTES)))
    megabytes = DATA_BYTES / 1e6
    print("| implementation | 16 MiB updates MB/s | 16 KiB updates MB/s | two threads take |")
    print("|---|---|---|---|")
    for name, make in candidates():
        large = fastest(lambda: hash_all(make, view, LARGE_UPDATE))
        small = fastest(lambda: hash_all(make, view, SMALL_UPDATE))
        two = fastest(lambda: in_two_threads(make, view))
        print(f"| {name} | {megabytes / large:.0f} | {megabytes / small:.0f} | {two / large:.2f}x one |", flush=True)


main()

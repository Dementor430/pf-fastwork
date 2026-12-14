import concurrent.futures
import threading
import urllib.parse
import urllib.request

SPAN = 32 << 20
CONNECTIONS = 4
TIMEOUT = 60
USER_AGENT = "bench-harness"


class ShortRead(Exception):
    pass


def url(endpoint, job, path):
    return f"{endpoint}/{job['repoId']}/resolve/{urllib.parse.quote(job['revision'])}/{urllib.parse.quote(path)}"


def spans(files, span=SPAN):
    return [
        (f["path"], start, min(start + span, f["size"]) - 1)
        for f in files
        for start in range(0, f["size"], span)
    ]


def fetch(endpoint, job, connections=CONNECTIONS, span=SPAN):
    local = threading.local()

    def read(path, start, end):
        if not hasattr(local, "buffer"):
            local.buffer = memoryview(bytearray(span))
        request = urllib.request.Request(
            url(endpoint, job, path), headers={"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
        )
        wanted, got = end - start + 1, 0
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            while got < wanted:
                count = response.readinto(local.buffer[got:wanted])
                if not count:
                    raise ShortRead(f"{path}: bytes {start}-{end} ended after {got} bytes")
                got += count
        return got

    with concurrent.futures.ThreadPoolExecutor(connections) as pool:
        return sum(pool.map(lambda piece: read(*piece), spans(job["files"], span)))

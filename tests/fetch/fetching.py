import random

from pf_fastwork.fetch import FileRequest
from pirateface.work import source

from scripted_origin import REPO, REVISION


def payload(size, seed=0):
    return random.Random(f"{seed}:{size}").randbytes(size)


def request(path, expected_size=None, offset=0):
    return FileRequest(REPO, REVISION, path, expected_size, offset)


def drain(source):
    received = bytearray()
    with source:
        for span in source:
            with span:
                received += span.data
    return bytes(received)


def outcome(run):
    try:
        return "ok", run()
    except Exception as error:
        return type(error).__name__, str(error)


def stock_drain(path, expected_size=None, offset=0, connections=1):
    received = bytearray()
    with source.open_file(
        REPO, REVISION, path, lambda count: None, lambda *end: None,
        offset=offset, expected_size=expected_size, connections=connections,
    ) as stream:
        while block := stream.read(16384):
            received += block
    return bytes(received)


class Pauses:
    def __init__(self):
        self.seconds = []

    def __call__(self, stop, seconds):
        self.seconds.append(seconds)
        return stop.is_set()

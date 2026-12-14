import contextlib
import urllib.parse

import pf_fast
from pirateface.seed import hub
from pirateface.work import source


class FetchedSpan:
    def __init__(self, fetched):
        self.data = memoryview(fetched)

    def release(self):
        self.data.release()


def span_source(repo, revision, span, connections=source.CONNECTIONS):
    @contextlib.contextmanager
    def open_spans(file):
        path = file["path"]
        quoted = f"{urllib.parse.quote(revision)}/{urllib.parse.quote(path)}"
        url = f"{source.HF}/{repo}/resolve/{quoted}"
        with pf_fast.SpanFetcher(url, hub.headers(), path, file["size"], span, connections) as fetcher:
            yield (FetchedSpan(fetched) for fetched in fetcher)

    return open_spans

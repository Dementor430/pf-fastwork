import threading
import time

import pytest
from pirateface.work import source

from fetching import Pauses
from scripted_origin import ScriptedOrigin

THREAD_EXIT_TIMEOUT = 5


@pytest.fixture
def origin(monkeypatch):
    with ScriptedOrigin() as scripted:
        monkeypatch.setattr(source, "HF", scripted.hub_endpoint)
        yield scripted


@pytest.fixture
def pauses():
    return Pauses()


def _fetch_threads():
    return [thread.name for thread in threading.enumerate() if thread.name.startswith("pf-fetch")]


@pytest.fixture(autouse=True)
def no_fetch_thread_survives():
    yield
    deadline = time.monotonic() + THREAD_EXIT_TIMEOUT
    while _fetch_threads() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not _fetch_threads()

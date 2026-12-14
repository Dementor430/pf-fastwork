import atexit
import os
import shutil
import socket
import tempfile

UNROUTABLE = "http://127.0.0.1:9"
CONFIG_HOME = tempfile.mkdtemp(prefix="pf-golden-config-")
atexit.register(shutil.rmtree, CONFIG_HOME, ignore_errors=True)
os.environ.update(HF_ENDPOINT=UNROUTABLE, PF_API=UNROUTABLE, XDG_CONFIG_HOME=CONFIG_HOME)
for leaked in ("HF_TOKEN", "PIRATEFACE_KEY", "PF_NO_BLOCK_PROOFS"):
    os.environ.pop(leaked, None)

import pytest
from pirateface.seed import hub as stock_hub
from pirateface.work import source

from fake_hub import FakeHub

LOOPBACK = "127.0.0.1"


def _builder_accepts_case(item):
    params = getattr(getattr(item, "callspec", None), "params", {})
    builder, case = params.get("builder"), params.get("golden")
    return builder is None or case is None or builder.accepts(case.piece_length, case.total_size)


def pytest_collection_modifyitems(config, items):
    deselected = [item for item in items if not _builder_accepts_case(item)]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if _builder_accepts_case(item)]


@pytest.fixture(scope="session", autouse=True)
def loopback_only():
    real_connect = socket.socket.connect

    def connect(sock, address):
        if not isinstance(address, tuple) or address[0] != LOOPBACK:
            raise AssertionError(f"the golden suite must stay on {LOOPBACK}, refused a connection to {address!r}")
        return real_connect(sock, address)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", connect)
        yield


@pytest.fixture(scope="session")
def hub():
    fake = FakeHub()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(source, "HF", fake.endpoint)
        patch.setattr(stock_hub, "HF", fake.endpoint)
        yield fake
    fake.close()

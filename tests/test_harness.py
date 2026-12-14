import socket
import urllib.request

import pytest
from pirateface.seed import hybrid

from builders import BUILDERS
from cases import MULTI_FILE_CASES, PIECE_LENGTHS
from golden import publish, require_available

TARGET = hybrid.TARGET_PIECES
LIMIT = hybrid.MAX_PIECES


def test_swept_piece_lengths_are_exactly_what_stock_can_choose():
    doubling_totals = [TARGET * length + extra for length in PIECE_LENGTHS for extra in (0, 1)]
    capped_totals = [LIMIT * length + extra for length in PIECE_LENGTHS for extra in (0, 1)]
    chosen = {hybrid.piece_length(total) for total in [0, 1, *doubling_totals, *capped_totals, 1 << 62]}
    assert sorted(chosen) == PIECE_LENGTHS


def _covers(ranges, size):
    reached = 0
    for start, end in sorted(ranges):
        if start > reached:
            return False
        reached = max(reached, end + 1)
    return reached >= size


@pytest.mark.parametrize("builder", BUILDERS, ids=lambda builder: builder.name)
def test_builder_fetches_every_byte_from_the_fake_hub(hub, builder):
    require_available(builder)
    golden = publish(hub, MULTI_FILE_CASES[0])
    builder.build(golden.request)
    for path, size in golden.case.sizes.items():
        ranges = [(start, end) for served, start, end in hub.served_ranges if served.endswith("/" + path)]
        assert _covers(ranges, size), f"{builder.name} did not fetch all of {path} from the fake hub"


def test_connections_beyond_loopback_are_refused():
    with socket.socket() as sock, pytest.raises(AssertionError, match="must stay on 127.0.0.1"):
        sock.connect(("192.0.2.1", 80))


def test_fake_hub_serves_ranges_and_redirects_to_its_cdn(hub):
    hub.publish("org/repo", "rev", {"dir/file name.bin": b"0123456789"}, redirect_to_cdn=True)
    request = urllib.request.Request(
        f"{hub.endpoint}/org/repo/resolve/rev/dir/file%20name.bin", headers={"Range": "bytes=2-99"}
    )
    with urllib.request.urlopen(request) as response:
        assert response.status == 206
        assert response.headers["Content-Range"] == "bytes 2-9/10"
        assert response.read() == b"23456789"
        assert "/cdn/" in response.geturl()

import socket
import urllib.request

import pytest
from pirateface.seed import hybrid

from bencoded import decode
from builders import BUILDERS
from cases import BLOCK, MULTI_FILE_CASES, PIECE_LAYER_ORDER_CASE, PIECE_LENGTH_CASES, PIECE_LENGTHS, SPAN_CASES
from golden import publish, require_available

TARGET = hybrid.TARGET_PIECES
LIMIT = hybrid.MAX_PIECES


def test_swept_piece_lengths_are_exactly_what_stock_can_choose():
    doubling_totals = [TARGET * length + extra for length in PIECE_LENGTHS for extra in (0, 1)]
    capped_totals = [LIMIT * length + extra for length in PIECE_LENGTHS for extra in (0, 1)]
    chosen = {hybrid.piece_length(total) for total in [0, 1, *doubling_totals, *capped_totals, 1 << 62]}
    assert sorted(chosen) == PIECE_LENGTHS


def test_every_swept_piece_length_pads_its_piece_layer():
    for case in PIECE_LENGTH_CASES:
        pieces = -(-max(case.sizes.values()) // case.piece_length)
        assert pieces >= 3 and pieces & (pieces - 1), f"{case.name} never hashes the piece pad"


def test_no_static_span_needs_more_requests_than_blocks():
    for case in SPAN_CASES:
        assert case.span >= BLOCK, f"{case.name} would take {case.total_size // case.span} range requests"


def test_piece_layer_case_has_roots_out_of_file_order(hub):
    torrent = decode(publish(hub, PIECE_LAYER_ORDER_CASE).expected.torrent)
    tree = torrent[b"info"][b"file tree"]
    roots_in_file_order = [tree[path.encode()][b""][b"pieces root"] for path in sorted(PIECE_LAYER_ORDER_CASE.sizes)]
    assert len(roots_in_file_order) >= 4
    assert roots_in_file_order != sorted(roots_in_file_order)
    assert list(torrent[b"piece layers"]) == sorted(roots_in_file_order)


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

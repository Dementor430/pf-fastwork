import dataclasses
import io
import os

import pytest
from pirateface.seed import hybrid, proofs

from builders import BuildRequest, BuildResult, sidecar

REPO = "golden/model"
REVISION = "rev0"
TRACKERS = ("http://tracker.invalid/announce", "http://backup.invalid/announce")
REQUIRE_ALL_BUILDERS = "PF_GOLDEN_REQUIRE_ALL_BUILDERS"
COMPARED_FIELDS = ("v1_infohash", "v2_infohash", "sha256_sums", "block_index", "block_hashes", "torrent")


@dataclasses.dataclass(frozen=True)
class Golden:
    case: object
    request: BuildRequest
    expected: BuildResult = dataclasses.field(repr=False)


def stock_build(case, contents):
    paths = sorted((path.split("/") for path in contents), key=hybrid.torrent_order)
    sources = [(parts, lambda data=contents["/".join(parts)]: io.BytesIO(data)) for parts in paths]
    sums = {}
    with proofs.BlockHashes() as blocks:
        torrent, v1, v2 = hybrid.build_from(
            REPO.split("/")[1], sources, list(TRACKERS), case.piece_length, sums, blocks
        )
        return BuildResult(torrent, v1, v2, sums, *sidecar(blocks))


def publish(hub, case):
    contents = case.contents()
    hub.publish(REPO, REVISION, contents, redirect_to_cdn=case.redirect_to_cdn)
    files = tuple({"path": path, "size": size} for path, size in case.sizes.items())
    request = BuildRequest(hub.endpoint, REPO, REVISION, files, TRACKERS, case.piece_length, case.span)
    return Golden(case, request, stock_build(case, contents))


def require_available(builder):
    reason = builder.unavailable_reason()
    if reason is None:
        return
    if os.environ.get(REQUIRE_ALL_BUILDERS):
        pytest.fail(f"{builder.name} is unavailable and {REQUIRE_ALL_BUILDERS} is set: {reason}")
    pytest.skip(reason)


def assert_identical_to_stock(builder, golden):
    actual = builder.build(golden.request)
    differing = [name for name in COMPARED_FIELDS if getattr(actual, name) != getattr(golden.expected, name)]
    assert not differing, (
        f"{builder.name} differs from stock pirateface for {golden.case}: {', '.join(differing)}; "
        f"v1 {actual.v1_infohash} != {golden.expected.v1_infohash}, "
        f"v2 {actual.v2_infohash} != {golden.expected.v2_infohash}"
    )

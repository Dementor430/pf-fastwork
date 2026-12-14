import hashlib

import pytest

from bencoded import info_bytes
from builders import BUILDERS
from cases import CASES, SPAN_NOT_A_PIECE_MULTIPLE_CASES
from frozen_goldens import FROZEN_INFOHASHES
from golden import assert_identical_to_stock, publish, require_available

PROTOTYPE_SPAN_DIVERGENCE = (
    "the prototype cuts pieces per fetched span, so a span that is not a multiple of the piece length "
    "changes the torrent: https://github.com/Dementor430/pf-fastwork/issues/14"
)
KNOWN_DIVERGENCES = {
    (case.name, builder.name): PROTOTYPE_SPAN_DIVERGENCE
    for case in SPAN_NOT_A_PIECE_MULTIPLE_CASES
    for builder in BUILDERS
    if builder.name.startswith("prototype-")
}


@pytest.fixture(scope="module", params=CASES, ids=lambda case: case.name)
def golden(request, hub):
    return publish(hub, request.param)


def test_case_names_are_unique():
    assert len({case.name for case in CASES}) == len(CASES)


def test_every_case_has_a_frozen_golden():
    assert sorted(FROZEN_INFOHASHES) == sorted(case.name for case in CASES)


def test_stock_matches_the_frozen_infohashes(golden):
    actual = (golden.expected.v1_infohash, golden.expected.v2_infohash)
    assert actual == FROZEN_INFOHASHES.get(golden.case.name), (
        f"stock pirateface no longer builds the committed torrent for {golden.case.name}: got {actual}. "
        "Stock itself changed (or the case did); confirm against a clean pirateface install before refreezing"
    )


def test_stock_infohashes_hash_the_info_dictionary(golden):
    info = info_bytes(golden.expected.torrent)
    assert hashlib.sha1(info).hexdigest() == golden.expected.v1_infohash
    assert hashlib.sha256(info).hexdigest() == golden.expected.v2_infohash


@pytest.mark.parametrize("builder", BUILDERS, ids=lambda builder: builder.name)
def test_builder_is_byte_identical_to_stock(request, golden, builder):
    require_available(builder)
    known_divergence = KNOWN_DIVERGENCES.get((golden.case.name, builder.name))
    if known_divergence:
        request.applymarker(pytest.mark.xfail(strict=True, raises=AssertionError, reason=known_divergence))
    assert_identical_to_stock(builder, golden)

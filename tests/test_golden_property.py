import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from builders import BUILDERS
from cases import BLOCK, DEFAULT_SPAN, SMALLEST_PIECE, UNALIGNED_SMALL_SPAN, Case
from golden import assert_identical_to_stock, publish, require_available

MAX_FILES = 5
MAX_PIECES_PER_FILE = 3
MAX_FILE_SIZE = MAX_PIECES_PER_FILE * SMALLEST_PIECE + BLOCK + 1
MAX_PATH_DEPTH = 3
EXAMPLES_PER_BUILDER = 40
MAX_TRACKERS = 4
SPANS = [UNALIGNED_SMALL_SPAN, SMALLEST_PIECE, 2 * SMALLEST_PIECE, 4 * SMALLEST_PIECE, DEFAULT_SPAN]

_boundary_sizes = st.builds(
    lambda pieces, offset: max(0, pieces * SMALLEST_PIECE + offset),
    st.integers(0, MAX_PIECES_PER_FILE),
    st.sampled_from([-BLOCK - 1, -BLOCK, -1, 0, 1, BLOCK - 1, BLOCK, BLOCK + 1]),
)
_sizes = st.one_of(_boundary_sizes, st.integers(0, MAX_FILE_SIZE), st.integers(0, 2 * BLOCK))
_components = st.text("abAB01._- é#?%", min_size=1, max_size=4).filter(lambda name: name not in (".", ".."))
_paths = st.lists(_components, min_size=1, max_size=MAX_PATH_DEPTH).map("/".join)


_repo_names = st.text("abAB01._-", min_size=1, max_size=8).filter(lambda name: name not in (".", ".."))
_revisions = st.sampled_from(["main", "rev0", "0123456789abcdef0123456789abcdef01234567"])
_trackers = st.builds("http://tracker-{}.invalid/announce".format, st.integers(0, 9))


def _no_file_is_also_a_folder(paths):
    return not any(other.startswith(path + "/") for path in paths for other in paths)


@st.composite
def cases(draw):
    paths = draw(st.lists(_paths, min_size=1, max_size=MAX_FILES, unique=True).filter(_no_file_is_also_a_folder))
    sizes = {path: draw(_sizes) for path in paths}
    seed = draw(st.integers(0, 2**32 - 1))
    return Case(
        f"property-{seed}",
        sizes,
        span=draw(st.sampled_from(SPANS)),
        repo=f"org/{draw(_repo_names)}",
        revision=draw(_revisions),
        trackers=tuple(draw(st.lists(_trackers, min_size=1, max_size=MAX_TRACKERS, unique=True))),
    )


@pytest.mark.parametrize("builder", BUILDERS, ids=[builder.name for builder in BUILDERS])
@settings(max_examples=EXAMPLES_PER_BUILDER, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(case=cases())
def test_random_file_sets_are_byte_identical_to_stock(hub, builder, case):
    require_available(builder)
    assert builder.accepts(case.piece_length, case.total_size)
    assert_identical_to_stock(builder, publish(hub, case))

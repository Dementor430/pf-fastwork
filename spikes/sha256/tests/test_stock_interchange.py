import hashlib
import os
from pathlib import Path

import pytest
import resumablesha256
import sha256_spike
from pirateface.work.resumable_hash import ResumableSHA256

IMPLEMENTATIONS = sha256_spike.implementations()
MESSAGE = bytes((i * 7 + 3) % 251 for i in range(1_300_007))
DIGEST = hashlib.sha256(MESSAGE).hexdigest()
OFFSETS = [64, 16_384, 262_144, 1_048_576, 1_048_640]
FIXTURE_BYTES = 300_000
FIXTURE_OFFSET = 262_144
BEYOND_FOUR_GIB = 5 << 30
BEYOND_FOUR_GIB_CHUNK = os.urandom(64 << 20)
BEYOND_FOUR_GIB_TAIL = os.urandom(1_000_003)
FIXTURE = (Path(__file__).parent / "fixtures" / "stock_checkpoint.txt").read_text().split()

every_implementation = pytest.mark.parametrize("implementation", IMPLEMENTATIONS)
every_offset = pytest.mark.parametrize("offset", OFFSETS)


def stock_checkpoint(offset):
    stock = ResumableSHA256()
    stock.update(MESSAGE[:offset])
    return stock.checkpoint()


def candidate_checkpoint(implementation, offset):
    candidate = sha256_spike.Hasher(implementation)
    candidate.update(MESSAGE[:offset])
    return candidate.checkpoint()


def test_stock_dependency_is_resumablesha256_1_0():
    import importlib.metadata

    assert importlib.metadata.version("resumablesha256") == "1.0"
    assert importlib.metadata.version("pirateface") == "0.3.0"
    assert ResumableSHA256.__module__ == "pirateface.work.resumable_hash"
    assert resumablesha256.sha256().hexdigest() == hashlib.sha256().hexdigest()


def test_stock_still_produces_the_committed_fixture():
    stock = ResumableSHA256()
    stock.update(MESSAGE[:FIXTURE_OFFSET])
    assert stock.checkpoint().hex() == FIXTURE[0]
    stock.update(MESSAGE[FIXTURE_OFFSET:FIXTURE_BYTES])
    assert stock.hexdigest() == FIXTURE[1] == hashlib.sha256(MESSAGE[:FIXTURE_BYTES]).hexdigest()


@every_implementation
@every_offset
def test_candidate_state_bytes_equal_stock_state_bytes(implementation, offset):
    assert candidate_checkpoint(implementation, offset) == stock_checkpoint(offset)


@every_implementation
@every_offset
def test_candidate_finishes_from_stock_state(implementation, offset):
    candidate = sha256_spike.Hasher.restore(implementation, stock_checkpoint(offset), offset)
    candidate.update(MESSAGE[offset:])
    assert candidate.hexdigest() == DIGEST


@every_implementation
@every_offset
def test_stock_finishes_from_candidate_state(implementation, offset):
    stock = ResumableSHA256.restore(candidate_checkpoint(implementation, offset), offset)
    stock.update(MESSAGE[offset:])
    assert stock.hexdigest() == DIGEST


@every_implementation
def test_state_passes_back_and_forth_at_every_piece_boundary(implementation):
    piece = 262_144
    state, stock_turn = None, True
    for offset in range(0, len(MESSAGE) - piece, piece):
        if stock_turn:
            hasher = ResumableSHA256.restore(state, offset) if state else ResumableSHA256()
        elif state:
            hasher = sha256_spike.Hasher.restore(implementation, state, offset)
        else:
            hasher = sha256_spike.Hasher(implementation)
        hasher.update(MESSAGE[offset : offset + piece])
        state, stock_turn = hasher.checkpoint(), not stock_turn
    resumed = offset + piece
    candidate = sha256_spike.Hasher.restore(implementation, state, resumed)
    candidate.update(MESSAGE[resumed:])
    stock = ResumableSHA256.restore(state, resumed)
    stock.update(MESSAGE[resumed:])
    assert candidate.hexdigest() == stock.hexdigest() == DIGEST


@every_implementation
def test_candidate_refuses_checkpoint_off_block_boundary_like_stock(implementation):
    candidate, stock = sha256_spike.Hasher(implementation), ResumableSHA256()
    candidate.update(MESSAGE[:100])
    stock.update(MESSAGE[:100])
    with pytest.raises(ValueError, match="64-byte boundary"):
        stock.checkpoint()
    with pytest.raises(ValueError, match="64-byte boundary"):
        candidate.checkpoint()


@every_implementation
@pytest.mark.parametrize("wrap", [bytes, bytearray, memoryview, lambda data: memoryview(bytearray(data))[:]])
def test_update_accepts_any_contiguous_buffer(implementation, wrap):
    candidate = sha256_spike.Hasher(implementation)
    candidate.update(wrap(MESSAGE))
    assert candidate.hexdigest() == DIGEST


@every_implementation
def test_update_rejects_strided_buffer(implementation):
    with pytest.raises(BufferError):
        sha256_spike.Hasher(implementation).update(memoryview(MESSAGE)[::2])


@every_implementation
def test_hexdigest_does_not_end_the_stream(implementation):
    candidate = sha256_spike.Hasher(implementation)
    candidate.update(MESSAGE[:1000])
    assert candidate.hexdigest() == hashlib.sha256(MESSAGE[:1000]).hexdigest()
    candidate.update(MESSAGE[1000:])
    assert candidate.hexdigest() == DIGEST


@every_implementation
def test_candidate_refuses_state_at_another_offset_like_stock(implementation):
    state = stock_checkpoint(262_144)
    for wrong_offset in [64, 262_080, 262_208, 524_288]:
        with pytest.raises(ValueError, match="does not match source offset"):
            ResumableSHA256.restore(state, wrong_offset)
        with pytest.raises(ValueError, match="does not match source offset"):
            sha256_spike.Hasher.restore(implementation, state, wrong_offset)


@every_implementation
def test_candidate_refuses_unaligned_offset_like_stock(implementation):
    state = stock_checkpoint(262_144)
    with pytest.raises(ValueError, match="invalid SHA-256 checkpoint"):
        ResumableSHA256.restore(state, 262_145)
    with pytest.raises(ValueError, match="invalid SHA-256 checkpoint"):
        sha256_spike.Hasher.restore(implementation, state, 262_145)


def feed_beyond_four_gib(hasher):
    for _ in range(BEYOND_FOUR_GIB // len(BEYOND_FOUR_GIB_CHUNK)):
        hasher.update(BEYOND_FOUR_GIB_CHUNK)
    return hasher


@pytest.fixture(scope="module")
def stock_beyond_four_gib():
    stock = feed_beyond_four_gib(ResumableSHA256())
    state = stock.checkpoint()
    stock.update(BEYOND_FOUR_GIB_TAIL)
    reference = feed_beyond_four_gib(hashlib.sha256())
    reference.update(BEYOND_FOUR_GIB_TAIL)
    assert stock.hexdigest() == reference.hexdigest()
    return state, reference.hexdigest()


@every_implementation
def test_state_and_digest_match_stock_beyond_four_gib(implementation, stock_beyond_four_gib):
    stock_state, digest = stock_beyond_four_gib
    assert int.from_bytes(stock_state[:8], "big") == BEYOND_FOUR_GIB * 8 > 1 << 35
    candidate = feed_beyond_four_gib(sha256_spike.Hasher(implementation))
    assert candidate.checkpoint() == stock_state
    candidate.update(BEYOND_FOUR_GIB_TAIL)
    assert candidate.hexdigest() == digest
    from_stock = sha256_spike.Hasher.restore(implementation, stock_state, BEYOND_FOUR_GIB)
    from_stock.update(BEYOND_FOUR_GIB_TAIL)
    assert from_stock.hexdigest() == digest
    stock = ResumableSHA256.restore(candidate_checkpoint_of(implementation, stock_state), BEYOND_FOUR_GIB)
    stock.update(BEYOND_FOUR_GIB_TAIL)
    assert stock.hexdigest() == digest


def candidate_checkpoint_of(implementation, state):
    return sha256_spike.Hasher.restore(implementation, state, BEYOND_FOUR_GIB).checkpoint()

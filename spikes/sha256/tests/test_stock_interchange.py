import hashlib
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
    candidate = sha256_spike.Hasher(implementation, stock_checkpoint(offset))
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
        else:
            hasher = sha256_spike.Hasher(implementation, state)
        hasher.update(MESSAGE[offset : offset + piece])
        state, stock_turn = hasher.checkpoint(), not stock_turn
    resumed = offset + piece
    candidate = sha256_spike.Hasher(implementation, state)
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

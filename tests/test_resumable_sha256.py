import ctypes
import hashlib
import importlib.metadata
import os
import struct
import threading
from pathlib import Path
import time

import pytest
import resumablesha256
from hypothesis import given, settings
from hypothesis import strategies as st
from pirateface.work.resumable_hash import ResumableSHA256 as Stock

from pf_fastwork import ResumableSha256, sha256_backend, sha256_backends

BACKENDS = sha256_backends()
MESSAGE = bytes((i * 7 + 3) % 251 for i in range(1_300_007))
DIGEST = hashlib.sha256(MESSAGE).hexdigest()
OFFSETS = [64, 16_384, 262_144, 1_048_576, 1_048_640]
PIECE = 262_144
INITIAL_WORDS = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
KNOWN_ANSWERS = [
    (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
    (
        b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
        "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
    ),
    (b"a" * 1_000_000, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"),
]
BEYOND_FOUR_GIB = 5 << 30
BEYOND_FOUR_GIB_CHUNK = os.urandom(64 << 20)
BEYOND_FOUR_GIB_TAIL = os.urandom(1_000_003)
RACE_BYTES = 256 << 20
CORE_FIXTURES = Path(__file__).parent.parent / "crates" / "pf-fastwork-core" / "tests" / "fixtures"
SYNTHETIC_STATE, SYNTHETIC_STATE_AFTER_TWO_BLOCKS, SYNTHETIC_DIGEST = (
    (CORE_FIXTURES / "stock_beyond_four_gib.txt").read_text().split()
)
SYNTHETIC_TAIL = MESSAGE[:1000]

every_backend = pytest.mark.parametrize("backend", BACKENDS)
every_offset = pytest.mark.parametrize("offset", OFFSETS)


def stock_state(offset):
    stock = Stock()
    stock.update(MESSAGE[:offset])
    return stock.checkpoint()


def native_state(backend, offset):
    native = ResumableSha256(backend)
    native.update(MESSAGE[:offset])
    return native.state()


def test_stock_is_pirateface_0_3_0_on_resumablesha256_1_0():
    assert importlib.metadata.version("pirateface") == "0.3.0"
    assert importlib.metadata.version("resumablesha256") == "1.0"
    assert resumablesha256.sha256().hexdigest() == hashlib.sha256().hexdigest()


def test_default_backend_is_the_first_available_and_aws_lc_where_it_is_built():
    assert sha256_backend() == BACKENDS[0]
    assert ResumableSha256().backend == sha256_backend()
    assert BACKENDS in (["aws-lc", "rust-crypto"], ["rust-crypto"])


def test_unknown_backend_is_refused():
    with pytest.raises(ValueError, match="unknown SHA-256 backend 'openssl'"):
        ResumableSha256("openssl")
    with pytest.raises(ValueError, match="unknown SHA-256 backend 'openssl'"):
        ResumableSha256.restore(stock_state(64), 64, "openssl")


@every_backend
@pytest.mark.parametrize(("message", "expected"), KNOWN_ANSWERS, ids=["empty", "abc", "448-bits", "million-a"])
def test_known_answers(backend, message, expected):
    native = ResumableSha256(backend)
    native.update(message)
    assert native.backend == backend
    assert native.hexdigest() == expected
    assert native.digest() == bytes.fromhex(expected)


@every_backend
@settings(max_examples=200, deadline=None)
@given(data=st.binary(max_size=5000), cuts=st.lists(st.integers(min_value=0, max_value=5000), max_size=12))
def test_equals_hashlib_over_random_split_points(backend, data, cuts):
    bounds = [0, *sorted(min(cut, len(data)) for cut in cuts), len(data)]
    native = ResumableSha256(backend)
    for start, end in zip(bounds, bounds[1:]):
        native.update(data[start:end])
    assert native.digest() == hashlib.sha256(data).digest()


@every_backend
@settings(max_examples=25, deadline=None)
@given(cuts=st.lists(st.integers(min_value=0, max_value=len(MESSAGE)), max_size=6))
def test_equals_hashlib_over_random_split_points_of_a_large_message(backend, cuts):
    bounds = [0, *sorted(cuts), len(MESSAGE)]
    view = memoryview(MESSAGE)
    native = ResumableSha256(backend)
    for start, end in zip(bounds, bounds[1:]):
        native.update(view[start:end])
    assert native.hexdigest() == DIGEST


@every_backend
def test_fresh_state_is_zero_bits_and_the_initial_words(backend):
    assert ResumableSha256(backend).state() == struct.pack(">Q8I", 0, *INITIAL_WORDS) == Stock().checkpoint()


@every_backend
@every_offset
def test_state_bytes_equal_stock_state_bytes(backend, offset):
    state = native_state(backend, offset)
    assert type(state) is bytes and len(state) == 40
    assert state == stock_state(offset)


@every_backend
@every_offset
def test_native_finishes_from_stock_state(backend, offset):
    native = ResumableSha256.restore(stock_state(offset), offset, backend)
    assert native.backend == backend
    native.update(MESSAGE[offset:])
    assert native.hexdigest() == DIGEST


@every_backend
@every_offset
def test_stock_finishes_from_native_state(backend, offset):
    stock = Stock.restore(native_state(backend, offset), offset)
    stock.update(MESSAGE[offset:])
    assert stock.hexdigest() == DIGEST


@every_backend
def test_state_passes_back_and_forth_with_stock_at_every_piece_boundary(backend):
    state, stock_turn = None, True
    for offset in range(0, len(MESSAGE) - PIECE, PIECE):
        if stock_turn:
            hasher = Stock.restore(state, offset) if state else Stock()
            hasher.update(MESSAGE[offset : offset + PIECE])
            state = hasher.checkpoint()
        else:
            hasher = ResumableSha256.restore(state, offset, backend)
            hasher.update(MESSAGE[offset : offset + PIECE])
            state = hasher.state()
        stock_turn = not stock_turn
    resumed = offset + PIECE
    native = ResumableSha256.restore(state, resumed, backend)
    native.update(MESSAGE[resumed:])
    stock = Stock.restore(state, resumed)
    stock.update(MESSAGE[resumed:])
    assert native.hexdigest() == stock.hexdigest() == DIGEST


def test_restore_uses_the_default_backend_and_accepts_keywords():
    native = ResumableSha256.restore(state=stock_state(64), expected_bytes=64)
    assert native.backend == sha256_backend()


def test_restore_accepts_a_bytearray_state():
    native = ResumableSha256.restore(bytearray(stock_state(PIECE)), PIECE)
    native.update(MESSAGE[PIECE:])
    assert native.hexdigest() == DIGEST


@every_backend
@pytest.mark.parametrize("length", [1, 63, 65, 100, 127])
def test_state_off_a_block_boundary_is_refused_like_stock(backend, length):
    native, stock = ResumableSha256(backend), Stock()
    native.update(MESSAGE[:length])
    stock.update(MESSAGE[:length])
    with pytest.raises(ValueError, match="^SHA-256 checkpoint requires a 64-byte boundary$"):
        stock.checkpoint()
    with pytest.raises(ValueError, match="^SHA-256 checkpoint requires a 64-byte boundary$"):
        native.state()
    assert native.hexdigest() == hashlib.sha256(MESSAGE[:length]).hexdigest()


@every_backend
@pytest.mark.parametrize("wrong_offset", [0, 64, 262_080, 262_208, 524_288, 1 << 61])
def test_restore_at_another_offset_is_refused_like_stock(backend, wrong_offset):
    state = stock_state(PIECE)
    with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
        Stock.restore(state, wrong_offset)
    with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
        ResumableSha256.restore(state, wrong_offset, backend)


@every_backend
@pytest.mark.parametrize("unaligned_offset", [-64, -1, 1, 63, PIECE + 1, (1 << 64) + 1])
def test_restore_at_an_unaligned_or_negative_offset_is_refused_like_stock(backend, unaligned_offset):
    state = stock_state(PIECE)
    with pytest.raises(ValueError, match="^invalid SHA-256 checkpoint$"):
        Stock.restore(state, unaligned_offset)
    with pytest.raises(ValueError, match="^invalid SHA-256 checkpoint$"):
        ResumableSha256.restore(state, unaligned_offset, backend)


@every_backend
@pytest.mark.parametrize("size", [0, 39, 41, 112])
def test_restore_of_a_state_of_the_wrong_size_is_refused_like_stock(backend, size):
    state = (stock_state(PIECE) * 3)[:size]
    with pytest.raises(ValueError, match="^invalid SHA-256 checkpoint$"):
        Stock.restore(state, PIECE)
    with pytest.raises(ValueError, match="^invalid SHA-256 checkpoint$"):
        ResumableSha256.restore(state, PIECE, backend)


@every_backend
def test_restore_beyond_the_largest_offset_is_refused(backend):
    with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
        ResumableSha256.restore(stock_state(PIECE), 1 << 64, backend)


def test_restore_accepts_a_memoryview_state():
    native = ResumableSha256.restore(memoryview(stock_state(PIECE)), PIECE)
    native.update(MESSAGE[PIECE:])
    assert native.hexdigest() == DIGEST


@every_backend
def test_restore_of_zero_bits_at_an_offset_whose_bit_count_overflows_is_refused_like_stock(backend):
    zero_bits = Stock().checkpoint()
    for overflowing in (1 << 61, 1 << 62, 1 << 63, 1 << 64):
        with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
            Stock.restore(zero_bits, overflowing)
        with pytest.raises(ValueError, match="^SHA-256 checkpoint length does not match source offset$"):
            ResumableSha256.restore(zero_bits, overflowing, backend)


def test_stock_still_produces_the_synthetic_fixture_beyond_four_gib():
    state = bytes.fromhex(SYNTHETIC_STATE)
    assert int.from_bytes(state[:8], "big") == BEYOND_FOUR_GIB * 8
    stock = Stock.restore(state, BEYOND_FOUR_GIB)
    stock.update(SYNTHETIC_TAIL[:128])
    assert stock.checkpoint().hex() == SYNTHETIC_STATE_AFTER_TWO_BLOCKS
    stock.update(SYNTHETIC_TAIL[128:])
    assert stock.hexdigest() == SYNTHETIC_DIGEST


@every_backend
def test_digest_and_state_from_a_synthetic_state_beyond_four_gib_equal_stock(backend):
    state = bytes.fromhex(SYNTHETIC_STATE)
    native, stock = ResumableSha256.restore(state, BEYOND_FOUR_GIB, backend), Stock.restore(state, BEYOND_FOUR_GIB)
    assert native.state() == stock.checkpoint() == state
    native.update(SYNTHETIC_TAIL[:128])
    stock.update(SYNTHETIC_TAIL[:128])
    assert native.state() == stock.checkpoint()
    native.update(SYNTHETIC_TAIL[128:])
    stock.update(SYNTHETIC_TAIL[128:])
    assert native.hexdigest() == stock.hexdigest() == SYNTHETIC_DIGEST


@every_backend
def test_update_accepts_ctypes_arrays_like_stock(backend):
    flat = (ctypes.c_ubyte * len(MESSAGE)).from_buffer_copy(MESSAGE)
    words = (ctypes.c_uint32 * 4)(1, 2, 3, 4)
    grid = ((ctypes.c_ubyte * 3) * 5)()
    native, reference = ResumableSha256(backend), hashlib.sha256()
    for array in (flat, (ctypes.c_ubyte * 0)(), words, grid):
        native.update(array)
        reference.update(bytes(array))
    assert native.hexdigest() == reference.hexdigest()
    stock = Stock()
    stock.update(flat)
    stock.update((ctypes.c_ubyte * 0)())
    assert stock.hexdigest() == DIGEST


def test_restore_needs_an_integer_offset():
    with pytest.raises(TypeError):
        ResumableSha256.restore(stock_state(PIECE), "262144")


@every_backend
@pytest.mark.parametrize(
    "wrap",
    [bytes, bytearray, memoryview, lambda data: memoryview(bytearray(data)), lambda data: memoryview(data).cast("b")],
    ids=["bytes", "bytearray", "memoryview", "writable-memoryview", "signed-memoryview"],
)
def test_update_accepts_any_contiguous_byte_buffer(backend, wrap):
    native = ResumableSha256(backend)
    native.update(wrap(MESSAGE))
    assert native.hexdigest() == DIGEST


@every_backend
@pytest.mark.parametrize("empty", [b"", bytearray(), memoryview(b""), memoryview(MESSAGE)[5:5]])
def test_empty_updates_change_nothing(backend, empty):
    native = ResumableSha256(backend)
    native.update(empty)
    assert native.state() == Stock().checkpoint()
    native.update(MESSAGE[:PIECE])
    native.update(empty)
    assert native.state() == stock_state(PIECE)


@every_backend
@pytest.mark.parametrize("step", [1, 3, 7, 63, 65, 127, 4097])
def test_odd_sized_updates_equal_hashlib(backend, step):
    message = MESSAGE[: step * 150 + 1]
    native = ResumableSha256(backend)
    for start in range(0, len(message), step):
        native.update(message[start : start + step])
    assert native.hexdigest() == hashlib.sha256(message).hexdigest()


@every_backend
def test_update_reads_a_slice_of_a_larger_buffer_in_place(backend):
    buffer = bytearray(MESSAGE)
    native = ResumableSha256(backend)
    native.update(memoryview(buffer)[100:200_000])
    assert native.hexdigest() == hashlib.sha256(MESSAGE[100:200_000]).hexdigest()
    assert buffer == MESSAGE


@every_backend
def test_update_refuses_a_strided_buffer(backend):
    native = ResumableSha256(backend)
    with pytest.raises(BufferError, match="contiguous"):
        native.update(memoryview(MESSAGE)[::2])
    assert native.state() == Stock().checkpoint()


@every_backend
@pytest.mark.parametrize("not_a_buffer", ["text", 7, None, [1, 2, 3]])
def test_update_refuses_objects_without_a_buffer(backend, not_a_buffer):
    with pytest.raises(TypeError):
        ResumableSha256(backend).update(not_a_buffer)


@every_backend
def test_digest_does_not_end_the_stream(backend):
    native = ResumableSha256(backend)
    native.update(MESSAGE[:1000])
    assert native.hexdigest() == hashlib.sha256(MESSAGE[:1000]).hexdigest()
    assert native.digest() == native.digest()
    native.update(MESSAGE[1000:])
    assert native.hexdigest() == DIGEST
    assert native.digest().hex() == DIGEST


@every_backend
def test_update_lets_other_python_threads_run_throughout(backend):
    data = bytes(RACE_BYTES)
    native = ResumableSha256(backend)
    hashing = threading.Thread(target=native.update, args=(data,))
    started = previous = time.perf_counter()
    longest_pause = 0.0
    hashing.start()
    while hashing.is_alive():
        now = time.perf_counter()
        longest_pause = max(longest_pause, now - previous)
        previous = now
    hashing.join()
    assert longest_pause < (time.perf_counter() - started) / 4


@every_backend
def test_second_thread_using_a_busy_hasher_gets_an_error_and_the_hash_stays_correct(backend):
    data = os.urandom(RACE_BYTES)
    native = ResumableSha256(backend)
    refusals = []
    hashing = threading.Thread(target=native.update, args=(data,))
    hashing.start()
    while hashing.is_alive():
        for intrusion in (lambda: native.update(b""), native.hexdigest, native.digest, native.state):
            try:
                intrusion()
            except RuntimeError as error:
                refusals.append(str(error))
    hashing.join()
    assert refusals
    assert all("borrowed" in refusal for refusal in refusals)
    assert native.hexdigest() == hashlib.sha256(data).hexdigest()


def feed_beyond_four_gib(hasher):
    for _ in range(BEYOND_FOUR_GIB // len(BEYOND_FOUR_GIB_CHUNK)):
        hasher.update(BEYOND_FOUR_GIB_CHUNK)
    return hasher


@pytest.fixture(scope="module")
def stock_beyond_four_gib():
    stock = feed_beyond_four_gib(Stock())
    state = stock.checkpoint()
    stock.update(BEYOND_FOUR_GIB_TAIL)
    reference = feed_beyond_four_gib(hashlib.sha256())
    reference.update(BEYOND_FOUR_GIB_TAIL)
    assert stock.hexdigest() == reference.hexdigest()
    return state, reference.hexdigest()


@pytest.mark.slow
@every_backend
def test_state_and_digest_match_stock_beyond_four_gib(backend, stock_beyond_four_gib):
    stock_state_bytes, digest = stock_beyond_four_gib
    assert int.from_bytes(stock_state_bytes[:8], "big") == BEYOND_FOUR_GIB * 8 > 1 << 35
    native = feed_beyond_four_gib(ResumableSha256(backend))
    assert native.state() == stock_state_bytes
    native.update(BEYOND_FOUR_GIB_TAIL)
    assert native.hexdigest() == digest
    from_stock = ResumableSha256.restore(stock_state_bytes, BEYOND_FOUR_GIB, backend)
    from_stock.update(BEYOND_FOUR_GIB_TAIL)
    assert from_stock.hexdigest() == digest
    round_tripped = ResumableSha256.restore(stock_state_bytes, BEYOND_FOUR_GIB, backend).state()
    stock = Stock.restore(round_tripped, BEYOND_FOUR_GIB)
    stock.update(BEYOND_FOUR_GIB_TAIL)
    assert stock.hexdigest() == digest

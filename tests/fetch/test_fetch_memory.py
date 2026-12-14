import pytest

from pf_fastwork.fetch import Fetcher, MemoryFetcher, Span, SpanSource, TooManySpansHeld

from fetching import drain, payload, request

SIZES_AND_SPANS = [(0, 4), (1, 4), (3, 4), (4, 4), (5, 4), (17, 4), (5, 1), (9, 1 << 20)]


@pytest.mark.parametrize("size,span", SIZES_AND_SPANS)
def test_memory_source_covers_the_file_exactly_once_in_order(size, span):
    data = payload(size)
    with MemoryFetcher({"a.bin": data}, span=span) as fetcher, fetcher.open(request("a.bin", size)) as source:
        offsets, received = [], bytearray()
        for piece in source:
            with piece:
                offsets.append(piece.offset)
                assert 1 <= len(piece.data) <= span
                received += piece.data
    assert bytes(received) == data
    assert offsets == list(range(0, size, span))
    assert source.length == size and source.size == size


def test_memory_span_is_writable_without_changing_the_published_file():
    data = payload(8)
    with MemoryFetcher({"a.bin": data}, span=8) as fetcher, fetcher.open(request("a.bin", 8)) as source:
        with next(iter(source)) as piece:
            piece.data[0] ^= 0xFF
        assert drain(fetcher.open(request("a.bin", 8))) == data


def test_memory_source_starts_at_the_requested_offset():
    data = payload(10)
    with MemoryFetcher({"a.bin": data}, span=4) as fetcher:
        source = fetcher.open(request("a.bin", 10, offset=6))
        assert drain(source) == data[6:]


def test_memory_source_refuses_a_consumer_that_holds_more_spans_than_the_bound():
    with MemoryFetcher({"a.bin": payload(12)}, span=4, held_spans=2) as fetcher:
        source = iter(fetcher.open(request("a.bin", 12)))
        held = [next(source), next(source)]
        with pytest.raises(TooManySpansHeld):
            next(source)
        held[0].release()
        assert next(source).offset == 8


def test_adapters_satisfy_the_consumer_facing_ports():
    with MemoryFetcher({"a.bin": payload(4)}, span=4) as fetcher:
        source = fetcher.open(request("a.bin", 4))
        assert isinstance(fetcher, Fetcher) and isinstance(source, SpanSource)
        with next(iter(source)) as piece:
            assert isinstance(piece, Span)

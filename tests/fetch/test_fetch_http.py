import collections
import threading
import time

import pytest
from pirateface.work import source

from pf_fastwork.fetch import Fetcher, HttpFetcher, Span, SpanSource

from fetching import drain, payload, request, stock_drain
from scripted_origin import CDN, HUB, stall_body

SPAN = 1000
SETTLE = 0.2
SIZES_AND_SPANS = [(0, SPAN), (1, SPAN), (999, SPAN), (1000, SPAN), (1001, SPAN), (4500, SPAN), (7, 1), (3000, 1 << 20)]


def spans_of(size, span=SPAN):
    return -(-size // span)


def settled_requests(origin, expected):
    deadline = time.monotonic() + 5
    while len(origin.seen()) < expected and time.monotonic() < deadline:
        time.sleep(0.005)
    time.sleep(SETTLE)
    return len(origin.seen())


@pytest.fixture
def stock_span(monkeypatch):
    monkeypatch.setattr(source, "SPAN", SPAN)


@pytest.mark.parametrize("size,span", SIZES_AND_SPANS)
def test_http_source_covers_the_file_exactly_once_with_one_request_per_span(origin, size, span):
    data = payload(size)
    origin.publish({"a.bin": data})
    offsets, received = [], bytearray()
    with HttpFetcher(span=span) as fetcher, fetcher.open(request("a.bin", size)) as opened:
        for piece in opened:
            with piece:
                offsets.append(piece.offset)
                assert not piece.data.readonly and piece.data.contiguous
                received += piece.data
    assert bytes(received) == data
    assert offsets == list(range(0, size, span))
    assert len(origin.seen()) == spans_of(size, span)
    assert opened.length == size and opened.size == size


@pytest.mark.parametrize("size", [1, 1000, 4500])
def test_stock_needs_one_more_request_per_file_than_the_fetcher(origin, stock_span, size):
    data = payload(size)
    origin.publish({"a.bin": data})
    assert stock_drain("a.bin", size) == data
    assert len(origin.seen()) == spans_of(size) + 1
    origin.forget()
    with HttpFetcher(span=SPAN) as fetcher:
        assert drain(fetcher.open(request("a.bin", size))) == data
    assert len(origin.seen()) == spans_of(size)


def test_file_of_unknown_size_is_fetched_with_one_request_per_span(origin):
    data = payload(4500)
    origin.publish({"a.bin": data})
    with HttpFetcher(span=SPAN) as fetcher:
        opened = fetcher.open(request("a.bin"))
        assert drain(opened) == data
    assert len(origin.seen()) == 5 and opened.length == 4500


def test_redirect_to_the_cdn_costs_one_hub_request_per_file_and_no_probe(origin, stock_span):
    data = payload(4500)
    origin.publish({"a.bin": data}, redirect=CDN)
    with HttpFetcher(span=SPAN) as fetcher:
        assert drain(fetcher.open(request("a.bin", 4500))) == data
    assert (len(origin.seen(HUB)), len(origin.seen(CDN))) == (1, 5)
    origin.forget()
    assert stock_drain("a.bin", 4500) == data
    assert (len(origin.seen(HUB)), len(origin.seen(CDN))) == (1, 6)


def test_token_is_sent_to_the_hub_and_never_to_another_host(origin, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "secret")
    origin.publish({"a.bin": payload(2500)}, redirect=CDN)
    with HttpFetcher(span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 2500)))
    assert [seen.headers.get("authorization") for seen in origin.seen(HUB)] == ["Bearer secret"]
    assert [seen.headers.get("authorization") for seen in origin.seen(CDN)] == [None] * 3


def test_token_is_kept_across_a_redirect_on_the_same_host(origin, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "secret")
    origin.publish({"a.bin": payload(2500)}, redirect="mirror")
    with HttpFetcher(span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 2500)))
    assert len(origin.seen()) == 4
    assert {seen.headers.get("authorization") for seen in origin.seen()} == {"Bearer secret"}


def test_every_request_carries_the_stock_user_agent(origin):
    origin.publish({"a.bin": payload(2500)}, redirect=CDN)
    with HttpFetcher(span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 2500)))
    assert {seen.headers["user-agent"] for seen in origin.seen()} == {"pirateface/0.3.0"}


def test_path_and_revision_are_quoted_like_stock(origin):
    data = payload(10)
    origin.publish({"dir/file name#1.bin": data})
    with HttpFetcher(span=SPAN) as fetcher:
        assert drain(fetcher.open(request("dir/file name#1.bin", 10))) == data


def test_one_fetch_thread_reuses_one_connection_for_every_span(origin):
    origin.publish({"a.bin": payload(10_000)})
    with HttpFetcher(connections=1, span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 10_000)))
    assert len(origin.seen()) == 10 and origin.connections[HUB] == 1


def test_one_fetch_thread_keeps_one_connection_per_host(origin):
    origin.publish({"a.bin": payload(10_000), "b.bin": payload(3000)}, redirect=CDN)
    with HttpFetcher(connections=1, span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 10_000)))
        drain(fetcher.open(request("b.bin", 3000)))
    assert origin.connections == {HUB: 1, CDN: 1}


def test_connections_never_exceed_the_fetch_threads(origin):
    origin.publish({"a.bin": payload(40_000)})
    with HttpFetcher(connections=4, span=SPAN) as fetcher:
        drain(fetcher.open(request("a.bin", 40_000)))
    assert len(origin.seen()) == 40 and 1 <= origin.connections[HUB] <= 4


def test_stock_opens_a_connection_for_every_request(origin, stock_span):
    origin.publish({"a.bin": payload(10_000)})
    stock_drain("a.bin", 10_000)
    assert origin.connections[HUB] == len(origin.seen()) == 11


def test_connection_reuse_can_be_switched_off_for_comparison(origin):
    origin.publish({"a.bin": payload(10_000)})
    with HttpFetcher(connections=1, span=SPAN, reuse_connections=False) as fetcher:
        drain(fetcher.open(request("a.bin", 10_000)))
    assert origin.connections[HUB] == len(origin.seen()) == 10


def test_hundreds_of_small_files_share_threads_and_connections(origin):
    contents = {f"shard-{index % 7}/file-{index:03d}.bin": payload(index * 13 % 2500, index) for index in range(300)}
    origin.publish(contents, redirect=CDN)
    most_threads, received = 0, {}
    with HttpFetcher(connections=4, span=SPAN) as fetcher:
        opened = [(path, fetcher.open(request(path, len(data)))) for path, data in contents.items()]
        for path, one in opened:
            received[path] = drain(one)
            fetching = [thread for thread in threading.enumerate() if thread.name.startswith("pf-fetch")]
            most_threads = max(most_threads, len(fetching))
    assert received == contents
    assert most_threads <= 4
    assert origin.connections[HUB] <= 4 and origin.connections[CDN] <= 4
    assert len(origin.seen(CDN)) == sum(spans_of(len(data)) for data in contents.values())
    assert len(origin.seen(HUB)) == sum(1 for data in contents.values() if data)


def test_files_opened_ahead_are_fetched_ahead_up_to_the_connection_count(origin):
    contents = {f"file-{index}.bin": payload(500, index) for index in range(10)}
    origin.publish(contents)
    with HttpFetcher(connections=3, span=SPAN) as fetcher:
        opened = [fetcher.open(request(path, 500)) for path in contents]
        assert settled_requests(origin, 3) == 3
        assert [drain(one) for one in opened] == list(contents.values())
    assert len(origin.seen()) == 10


def test_fetch_runs_at_most_connection_count_spans_ahead_of_the_consumer(origin):
    origin.publish({"a.bin": payload(20_000)})
    with HttpFetcher(connections=3, span=SPAN) as fetcher:
        opened = fetcher.open(request("a.bin", 20_000))
        assert settled_requests(origin, 3) == 3
        first = next(iter(opened))
        assert settled_requests(origin, 4) == 4
        first.release()
        opened.close()


def test_no_more_spans_are_alive_than_connections_plus_the_held_allowance(origin):
    data = payload(60_000)
    origin.publish({"a.bin": data})
    held, buffers, most, received = collections.deque(), set(), 0, bytearray()
    with HttpFetcher(connections=3, span=SPAN, held_spans=2) as fetcher, fetcher.open(request("a.bin", 60_000)) as opened:
        for piece in opened:
            received += piece.data
            buffers.add(id(piece.data.obj))
            held.append(piece)
            if len(held) > 2:
                held.popleft().release()
            most = max(most, fetcher.spans_alive)
    assert bytes(received) == data
    assert most <= 5 and len(buffers) <= 5


def test_consumer_that_holds_every_buffer_waits_until_it_releases_one(origin):
    data = payload(5000)
    origin.publish({"a.bin": data})
    with HttpFetcher(connections=1, span=SPAN, held_spans=1) as fetcher:
        spans = iter(fetcher.open(request("a.bin", 5000)))
        first, second = next(spans), next(spans)
        third = []
        waiting = threading.Thread(target=lambda: third.append(next(spans)))
        waiting.start()
        waiting.join(SETTLE)
        assert waiting.is_alive() and fetcher.spans_alive == 2
        first.release()
        waiting.join(5)
        assert third and third[0].offset == 2000 and bytes(third[0].data) == data[2000:3000]
        second.release()
        third[0].release()


def test_progress_is_reported_for_every_delivered_byte(origin):
    origin.publish({"a.bin": payload(4500)})
    reported = []
    with HttpFetcher(span=SPAN, on_read=reported.append) as fetcher:
        drain(fetcher.open(request("a.bin", 4500)))
    assert reported == [1000, 1000, 1000, 1000, 500]


def test_rate_limiter_is_charged_for_every_byte_in_reads_no_larger_than_the_stock_chunk(origin, monkeypatch):
    monkeypatch.setattr(source, "CHUNK", 256)
    origin.publish({"a.bin": payload(4500)})
    charged = []

    class Limiter:
        def wait(self, count):
            charged.append(count)

    with HttpFetcher(span=SPAN, rate_limiter=Limiter()) as fetcher:
        drain(fetcher.open(request("a.bin", 4500)))
    assert sum(charged) == 4500 and max(charged) <= 256


def test_resume_fetches_only_from_the_offset(origin):
    data = payload(4500)
    origin.publish({"a.bin": data})
    with HttpFetcher(connections=1, span=SPAN) as fetcher:
        opened = fetcher.open(request("a.bin", 4500, offset=2500))
        offsets = []
        with opened:
            for piece in opened:
                with piece:
                    offsets.append(piece.offset)
                    assert bytes(piece.data) == data[piece.offset : piece.offset + len(piece.data)]
    assert offsets == [2500, 3500] and opened.size == 4500
    assert [(seen.start, seen.end) for seen in origin.seen()] == [(2500, 3499), (3500, 4499)]


def test_resume_at_the_end_of_the_file_sends_no_request(origin):
    origin.publish({"a.bin": payload(4500)})
    with HttpFetcher(span=SPAN) as fetcher:
        assert drain(fetcher.open(request("a.bin", 4500, offset=4500))) == b""
    assert origin.seen() == []


def test_source_closed_early_leaves_the_fetcher_usable(origin):
    contents = {"a.bin": payload(20_000), "b.bin": payload(3000, 1)}
    origin.publish(contents)
    with HttpFetcher(connections=2, span=SPAN) as fetcher:
        with fetcher.open(request("a.bin", 20_000)) as abandoned:
            next(iter(abandoned)).release()
        assert drain(fetcher.open(request("b.bin", 3000))) == contents["b.bin"]
        assert fetcher.spans_alive == 0
    assert len(origin.seen("a.bin")) < 20


def test_source_closed_before_its_fetch_started_gives_its_buffer_back(origin):
    origin.publish({"a.bin": payload(5000), "b.bin": payload(3000, 1)})
    origin.inject(stall_body(30, after=10), times=None)
    with HttpFetcher(connections=1, span=SPAN) as fetcher:
        stalled = fetcher.open(request("a.bin", 5000))
        settled_requests(origin, 1)
        stalled.close()
        queued = fetcher.open(request("b.bin", 3000))
        assert fetcher.spans_alive == 2
        queued.close()
        assert fetcher.spans_alive == 1
    assert origin.seen("b.bin") == []


def test_closing_the_fetcher_ends_a_fetch_that_waits_on_a_stalled_body(origin):
    origin.publish({"a.bin": payload(5000)})
    origin.inject(stall_body(30, after=10), times=None)
    failures = []

    def consume(spans):
        try:
            next(spans)
        except Exception as error:
            failures.append(error)

    fetcher = HttpFetcher(connections=2, span=SPAN)
    consumer = threading.Thread(target=consume, args=(iter(fetcher.open(request("a.bin", 5000))),))
    consumer.start()
    settled_requests(origin, 1)
    started = time.monotonic()
    fetcher.close()
    consumer.join(5)
    assert time.monotonic() - started < 5 and not consumer.is_alive()
    assert len(failures) == 1


def test_sources_must_be_consumed_in_the_order_they_were_opened(origin):
    origin.publish({"a.bin": payload(10), "b.bin": payload(10)})
    with HttpFetcher(span=SPAN) as fetcher:
        first, second = fetcher.open(request("a.bin", 10)), fetcher.open(request("b.bin", 10))
        with pytest.raises(RuntimeError, match="order"):
            next(iter(second))
        drain(first)
        drain(second)


@pytest.mark.parametrize("options", [{"span": 0}, {"connections": 0}, {"held_spans": 0}])
def test_fetcher_refuses_sizes_below_one(options):
    with pytest.raises(ValueError):
        HttpFetcher(**options)


def test_http_adapter_satisfies_the_consumer_facing_ports(origin):
    origin.publish({"a.bin": payload(10)})
    with HttpFetcher(span=SPAN) as fetcher, fetcher.open(request("a.bin", 10)) as opened:
        assert isinstance(fetcher, Fetcher) and isinstance(opened, SpanSource)
        with next(iter(opened)) as piece:
            assert isinstance(piece, Span)

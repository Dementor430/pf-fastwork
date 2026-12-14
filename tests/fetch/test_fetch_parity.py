import http.client
import threading
import time

import pytest
from pirateface.work import source
from pirateface.work.errors import WorkError, WorkUnreachable

from pf_fastwork.fetch import HttpFetcher
from pf_fastwork.fetch import transport

from fetching import Pauses, drain, outcome, payload, request, stock_drain
from scripted_origin import (
    CDN,
    HUB,
    cut_body,
    hang_up,
    respond,
    shifted_range,
    stall,
    stall_body,
    surplus_body,
    then_close_silently,
    whole_file_without_range,
    without_content_range,
)

SPAN = 1000
SIZE = 4500
ONE_SPAN_SIZE = 900
PATH = "a.bin"


def fetch(pauses, expected_size=SIZE, **options):
    with HttpFetcher(connections=1, span=SPAN, wait=pauses, **options) as fetcher:
        return drain(fetcher.open(request(PATH, expected_size)))


@pytest.fixture
def stock_pauses(monkeypatch):
    recorded = []
    monkeypatch.setattr(source, "SPAN", SPAN)
    monkeypatch.setattr(source.Stream, "_pause", lambda self, seconds: recorded.append(seconds))
    return recorded


@pytest.fixture
def published(origin):
    data = payload(SIZE)
    origin.publish({PATH: data})
    return data


FOREVER = None
SCENARIOS = {
    "unavailable on every attempt": lambda origin: origin.inject(respond(503), FOREVER),
    "rate limited on every attempt": lambda origin: origin.inject(respond(429), FOREVER),
    "request timeout status on every attempt": lambda origin: origin.inject(respond(408), FOREVER),
    "too early on every attempt": lambda origin: origin.inject(respond(425), FOREVER),
    "server error on every attempt": lambda origin: origin.inject(respond(500), FOREVER),
    "not found": lambda origin: origin.inject(respond(404), FOREVER),
    "forbidden": lambda origin: origin.inject(respond(403), FOREVER),
    "range not satisfiable": lambda origin: origin.inject(respond(416), FOREVER),
    "not modified": lambda origin: origin.inject(respond(304), FOREVER),
    "redirect without a location": lambda origin: origin.inject(respond(302), FOREVER),
    "redirect loop": lambda origin: origin.inject(respond(302, {"Location": "/loop"}), FOREVER),
    "redirect to a file url": lambda origin: origin.inject(respond(302, {"Location": "file:///etc/hostname"}), FOREVER),
    "whole file instead of the range": lambda origin: origin.inject(whole_file_without_range(), FOREVER),
    "another range than requested": lambda origin: origin.inject(shifted_range(), FOREVER),
    "partial content without a content range": lambda origin: origin.inject(without_content_range(), FOREVER),
    "body that never arrives": lambda origin: origin.inject(cut_body(0), FOREVER),
    "connection closed without an answer": lambda origin: origin.inject(hang_up(), FOREVER),
    "unavailable twice then served": lambda origin: origin.inject(respond(503), 2),
    "rate limited with retry after": lambda origin: origin.inject(respond(429, {"Retry-After": "7"}), 2),
    "retry after beyond the cap": lambda origin: origin.inject(respond(503, {"Retry-After": "86400"}), 1),
    "retry after as a date": lambda origin: origin.inject(respond(503, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), 1),
    "body cut once in a later span": lambda origin: origin.inject(cut_body(300), 1, start=2000),
    "body cut three times in a row": lambda origin: origin.inject(cut_body(0), 3, start=2000),
    "healthy": lambda origin: None,
}
FAILS_WHILE_READING_AHEAD = {"body that never arrives"}


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("leased", ["exact", "longer", "unknown"])
def test_outcome_and_waits_match_stock(origin, stock_pauses, pauses, scenario, leased):
    size = ONE_SPAN_SIZE if scenario in FAILS_WHILE_READING_AHEAD else SIZE
    expected_size = {"exact": size, "longer": size + 10, "unknown": None}[leased]
    origin.publish({PATH: payload(size)})
    SCENARIOS[scenario](origin)
    stock = outcome(lambda: stock_drain(PATH, expected_size))
    origin.publish({PATH: payload(size)})
    SCENARIOS[scenario](origin)
    ours = outcome(lambda: fetch(pauses, expected_size))
    assert ours == stock
    assert pauses.seconds == stock_pauses


def test_unavailable_host_is_given_up_after_three_attempts_with_two_waits(origin, published, pauses):
    origin.inject(respond(503), FOREVER)
    with pytest.raises(WorkUnreachable, match=r"a.bin: Hugging Face is temporarily unavailable \(503\) after 3 attempts"):
        fetch(pauses)
    assert len(origin.seen()) == 3 and pauses.seconds == [1.0, 2.0]


def test_rate_limit_names_itself(origin, published, pauses):
    origin.inject(respond(429), FOREVER)
    with pytest.raises(WorkUnreachable, match=r"is rate limiting this run \(429\) after 3 attempts"):
        fetch(pauses)


def test_refusal_is_not_retried(origin, published, pauses):
    origin.inject(respond(404), FOREVER)
    with pytest.raises(WorkError, match=r"a.bin: Hugging Face refused the request \(404\)") as raised:
        fetch(pauses)
    assert type(raised.value) is source._Refused
    assert len(origin.seen()) == 1 and pauses.seconds == []


def test_retry_after_sets_the_wait_up_to_the_stock_cap(origin, published, pauses):
    origin.inject(respond(429, {"Retry-After": "7"}), 1)
    origin.inject(respond(503, {"Retry-After": "86400"}), 1)
    assert fetch(pauses) == published
    assert pauses.seconds == [7.0, 300.0]


def test_unreachable_host_reports_the_stock_message(origin, published, pauses, monkeypatch):
    monkeypatch.setattr(source, "HF", "http://127.0.0.1:9")
    with pytest.raises(WorkUnreachable, match=r"could not open a.bin on Hugging Face: <urlopen error \[Errno 111\]"):
        fetch(pauses)
    assert pauses.seconds == [1.0, 2.0]


def test_whole_file_answer_is_refused(origin, published, pauses):
    origin.inject(whole_file_without_range(), FOREVER)
    with pytest.raises(WorkError, match="a.bin: Hugging Face would not serve the download from byte 0"):
        fetch(pauses)
    assert len(origin.seen()) == 1


def test_wrong_range_is_refused(origin, published, pauses):
    origin.inject(shifted_range(), 1, start=1000)
    with pytest.raises(WorkError, match="a.bin: Hugging Face returned an unexpected download range"):
        fetch(pauses)


def test_cut_body_is_reopened_where_it_stopped(origin, published, pauses):
    origin.inject(cut_body(300), 1, start=1000)
    assert fetch(pauses) == published
    assert (1300, 1999) in [(seen.start, seen.end) for seen in origin.seen()]
    assert pauses.seconds == [2.0]


def test_body_that_keeps_dropping_is_given_up_after_the_stock_number_of_drops(origin, published, pauses):
    origin.inject(cut_body(0), FOREVER, start=1000)
    with pytest.raises(WorkUnreachable, match=r"a.bin: the connection to Hugging Face kept dropping \(ended early\)"):
        fetch(pauses)
    assert pauses.seconds == [2.0, 4.0, 8.0]
    assert len([seen for seen in origin.seen() if seen.start == 1000]) == 4


def test_progress_resets_the_drop_count(origin, published, pauses):
    for cut_at in (1000, 1100, 1200, 1300, 1400, 1500):
        origin.inject(cut_body(100), 1, start=cut_at)
    assert fetch(pauses) == published
    assert pauses.seconds == [2.0] * 6


def test_stalled_body_is_reopened_without_a_wait(origin, published, pauses, monkeypatch):
    monkeypatch.setattr(source, "TIMEOUT", 0.3)
    monkeypatch.setattr(source, "CHUNK", 50)
    origin.inject(stall_body(30, after=100), 1, start=1000)
    assert fetch(pauses) == published
    assert (1100, 1999) in [(seen.start, seen.end) for seen in origin.seen()]
    assert pauses.seconds == []


def test_cdn_link_gets_the_short_timeout_and_the_hub_the_long_one(origin, published, pauses, monkeypatch):
    origin.publish({PATH: published}, redirect=CDN)
    monkeypatch.setattr(source, "CDN_TIMEOUT", 0.3)
    monkeypatch.setattr(source, "TIMEOUT", 30)
    origin.inject(stall(1.0), 1, role=CDN, start=0)
    origin.inject(stall(1.0), 1, role=CDN, start=1000)
    assert fetch(pauses) == published
    assert pauses.seconds == [1.0]
    assert len(origin.seen(HUB)) == 1


def test_expired_cdn_link_is_resolved_again_through_the_hub(origin, published, pauses):
    origin.publish({PATH: published}, redirect=CDN)
    received = bytearray()
    with HttpFetcher(connections=1, span=SPAN, wait=pauses) as fetcher, fetcher.open(request(PATH, SIZE)) as opened:
        for piece in opened:
            with piece:
                received += piece.data
            if piece.offset == 0:
                origin.expire_links()
    assert bytes(received) == published
    assert len(origin.seen(HUB)) == 2 and pauses.seconds == []
    assert sorted({seen.query for seen in origin.seen(CDN)}) == ["link=0", "link=1"]


def test_unavailable_cdn_link_is_not_resolved_again(origin, published, pauses):
    origin.publish({PATH: published}, redirect=CDN)
    origin.inject(respond(503), FOREVER, role=CDN, start=1000)
    with pytest.raises(WorkUnreachable, match=r"temporarily unavailable \(503\) after 3 attempts"):
        fetch(pauses)
    assert len(origin.seen(HUB)) == 1


def test_file_shorter_than_leased_is_delivered_and_then_reported_like_stock(origin, published, pauses):
    received = bytearray()
    with HttpFetcher(connections=1, span=SPAN, wait=pauses) as fetcher, fetcher.open(request(PATH, SIZE + 10)) as opened:
        with pytest.raises(WorkError, match="a.bin: short read from Hugging Face: expected 4510 bytes, got 4500"):
            for piece in opened:
                with piece:
                    received += piece.data
        with pytest.raises(WorkError, match="short read"):
            next(opened)
    assert bytes(received) == published


def test_file_longer_than_leased_fails_on_the_first_answer_with_the_stock_build_message(origin, published, pauses):
    with pytest.raises(WorkError, match=r"a.bin is 4500 bytes from Hugging Face, not 4000\.") as raised:
        fetch(pauses, expected_size=4000)
    assert type(raised.value) is WorkError
    assert len(origin.seen()) == 1


def test_body_longer_than_its_range_is_refused(origin, published, pauses):
    origin.inject(surplus_body(5), 1, start=1000)
    with pytest.raises(WorkError, match="a.bin: Hugging Face returned an unexpected download range"):
        fetch(pauses)


def test_idle_connection_closed_by_the_server_is_replaced_without_a_wait(origin, published, pauses):
    origin.inject(then_close_silently(), 1, start=1000)
    assert fetch(pauses) == published
    assert pauses.seconds == []
    assert origin.connections[HUB] == 2 and len(origin.seen()) == 5


def test_every_idle_close_is_recovered(origin, published, pauses):
    origin.inject(then_close_silently(), FOREVER)
    assert fetch(pauses) == published
    assert pauses.seconds == [] and origin.connections[HUB] == 5


def test_fresh_connection_closed_without_an_answer_raises_what_stock_raises(origin, published, pauses):
    origin.inject(hang_up(), FOREVER)
    with pytest.raises(http.client.RemoteDisconnected):
        fetch(pauses)
    assert pauses.seconds == []


def test_error_is_raised_again_on_the_next_read(origin, published, pauses):
    origin.inject(respond(404), FOREVER)
    with HttpFetcher(connections=1, span=SPAN, wait=pauses) as fetcher, fetcher.open(request(PATH, SIZE)) as opened:
        for _ in range(2):
            with pytest.raises(WorkError, match="refused the request"):
                next(opened)


def test_closing_the_fetcher_interrupts_a_backoff_wait(origin, published):
    origin.inject(respond(503), FOREVER)
    failures = []

    def consume(spans):
        try:
            next(spans)
        except Exception as error:
            failures.append(error)

    fetcher = HttpFetcher(connections=1, span=SPAN)
    consumer = threading.Thread(target=consume, args=(iter(fetcher.open(request(PATH, SIZE))),))
    consumer.start()
    time.sleep(0.2)
    started = time.monotonic()
    fetcher.close()
    consumer.join(5)
    assert time.monotonic() - started < 1 and not consumer.is_alive()
    assert [type(error) for error in failures] == [source._Stopped]


def test_request_that_stock_would_send_through_a_proxy_uses_the_stock_opener(origin, published, pauses, monkeypatch):
    monkeypatch.setattr(transport, "goes_through_proxy", lambda url: True)
    assert fetch(pauses) == published
    assert {seen.headers.get("connection") for seen in origin.seen()} == {"close"}
    assert len(origin.seen()) == 5


def test_proxy_decision_follows_the_proxies_stock_captured(monkeypatch):
    monkeypatch.setattr(transport, "stock_proxies", lambda: {"https": "http://proxy.invalid:3128"})
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert transport.goes_through_proxy("https://huggingface.co/x")
    assert not transport.goes_through_proxy("http://huggingface.co/x")
    monkeypatch.setenv("no_proxy", "huggingface.co")
    assert not transport.goes_through_proxy("https://huggingface.co/x")

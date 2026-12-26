from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest

from tests.conftest import FakeClock
from transitcore.errors import (
    ConfigurationError,
    InvalidResponseError,
    ProviderUnavailableError,
    RateLimitedError,
)
from transitcore.http import MAX_RETRY_WAIT, Fetched, HttpFetcher, RateLimiter
from transitcore.timeutil import now_utc

URL = "https://api.test/data"
Answer = httpx.Response | Exception


class Server:
    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        if isinstance(answer, Exception):
            raise answer
        return answer


async def get(fetcher: HttpFetcher, params: dict[str, Any], ttl: float = 10) -> Fetched:
    return await fetcher.get(URL, params, ttl=ttl, parse=lambda fetched: fetched)


def ok(value: Any = 1) -> httpx.Response:
    return httpx.Response(200, json={"value": value})


@pytest.fixture
def fetcher(clock: FakeClock) -> Callable[..., HttpFetcher]:
    def make(server: Server, **options: Any) -> HttpFetcher:
        http = httpx.AsyncClient(transport=httpx.MockTransport(server))
        limiter = RateLimiter(1000, 1000, clock=clock, sleep=clock.sleep)
        return HttpFetcher(http, limiter, clock=clock, sleep=clock.sleep, **options)

    return make


@pytest.mark.parametrize(
    "failure",
    [
        *(httpx.Response(status) for status in (429, 500, 502, 503, 504)),
        httpx.ConnectTimeout("slow"),
        httpx.ConnectError("down"),
    ],
)
async def test_recovers_from_temporary_failure(
    fetcher: Callable[..., HttpFetcher], failure: Answer
) -> None:
    server = Server(failure, ok())
    assert (await get(fetcher(server), {}, ttl=10)).data == {"value": 1}
    assert server.calls == 2


async def test_gives_up_after_all_attempts(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderUnavailableError, match="3 attempt"):
        await get(fetcher(server), {}, ttl=10)
    assert server.calls == 3


async def test_client_errors_are_not_retried(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(httpx.Response(400))
    with pytest.raises(ProviderUnavailableError, match="HTTP 400"):
        await get(fetcher(server), {}, ttl=10)
    assert server.calls == 1


async def test_waits_double_each_time(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("transitcore.http.random.uniform", lambda low, high: high)
    with pytest.raises(ProviderUnavailableError):
        await get(fetcher(Server(httpx.Response(500)), max_attempts=4), {})
    assert clock.sleeps == [2, 4, 8]


async def test_retry_after_seconds_is_obeyed(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    server = Server(httpx.Response(429, headers={"Retry-After": "7"}), ok())
    await get(fetcher(server), {}, ttl=10)
    assert clock.sleeps == [7.0]


async def test_retry_after_date_is_obeyed(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    date = format_datetime(now_utc() + timedelta(seconds=20), usegmt=True)
    server = Server(httpx.Response(503, headers={"Retry-After": date}), ok())
    await get(fetcher(server), {}, ttl=10)
    assert clock.sleeps[0] == pytest.approx(20, abs=2)


async def test_unreadable_retry_after_falls_back_to_backoff(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    server = Server(httpx.Response(503, headers={"Retry-After": "soon"}), ok())
    await get(fetcher(server), {}, ttl=10)
    assert 0 <= clock.sleeps[0] <= 2


async def test_long_retry_after_fails_at_once(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    wait = MAX_RETRY_WAIT + 1
    server = Server(httpx.Response(429, headers={"Retry-After": str(wait)}))
    with pytest.raises(RateLimitedError) as caught:
        await get(fetcher(server), {}, ttl=10)
    assert caught.value.retry_after == wait
    assert (server.calls, clock.sleeps) == (1, [])


async def test_html_error_page_is_an_invalid_response(
    fetcher: Callable[..., HttpFetcher],
) -> None:
    with pytest.raises(InvalidResponseError):
        await get(fetcher(Server(httpx.Response(200, text="<html>"))), {}, ttl=10)


async def test_cache_reuses_then_expires(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Follow the fake clock: real timestamps can be equal within one Windows clock tick.
    start = now_utc()
    monkeypatch.setattr("transitcore.http.now_utc", lambda: start + timedelta(seconds=clock.now))
    server = Server(ok("old"), ok("new"))
    subject = fetcher(server)
    first = await get(subject, {"a": 1, "b": 2}, ttl=10)
    clock.now = 9.9
    second = await get(subject, {"b": 2, "a": 1}, ttl=10)
    assert server.calls == 1
    assert second.observed_at == first.observed_at == start, (
        "cached data must keep its original age"
    )
    clock.now = 10
    assert (await get(subject, {"a": 1, "b": 2}, ttl=10)).data == {"value": "new"}


async def test_changing_a_result_does_not_change_the_cache(
    fetcher: Callable[..., HttpFetcher],
) -> None:
    subject = fetcher(Server(ok()))
    (await get(subject, {}, ttl=10)).data["value"] = "changed"
    assert (await get(subject, {}, ttl=10)).data == {"value": 1}


async def test_cache_drops_least_recently_used(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(ok())
    subject = fetcher(server, cache_entries=2)
    for item in ("a", "b", "a", "c", "a"):  # "c" pushes out "b", not "a"
        await get(subject, {"q": item}, ttl=10)
    assert server.calls == 3
    await get(subject, {"q": "b"}, ttl=10)
    assert server.calls == 4


async def test_failures_are_not_cached(fetcher: Callable[..., HttpFetcher]) -> None:
    subject = fetcher(Server(httpx.Response(400), ok()))
    with pytest.raises(ProviderUnavailableError):
        await get(subject, {}, ttl=10)
    assert (await get(subject, {}, ttl=10)).data == {"value": 1}


async def test_rate_limiter_allows_burst_then_spaces_requests(clock: FakeClock) -> None:
    limiter = RateLimiter(2, 3, clock=clock, sleep=clock.sleep)
    await asyncio.gather(*(limiter.acquire() for _ in range(5)))
    assert clock.sleeps == pytest.approx([0.5, 0.5])


async def test_rate_limiter_does_not_save_up_more_than_burst(clock: FakeClock) -> None:
    limiter = RateLimiter(2, 3, clock=clock, sleep=clock.sleep)
    clock.now = 1000
    for _ in range(4):
        await limiter.acquire()
    assert len(clock.sleeps) == 1


async def test_retries_also_pass_the_rate_limiter(clock: FakeClock) -> None:
    server = Server(httpx.Response(429, headers={"Retry-After": "0"}), ok())
    http = httpx.AsyncClient(transport=httpx.MockTransport(server))
    limiter = RateLimiter(0.1, 1, clock=clock, sleep=clock.sleep)
    subject = HttpFetcher(http, limiter, clock=clock, sleep=clock.sleep)
    await get(subject, {}, ttl=1)
    assert clock.now == pytest.approx(10)


async def test_rejected_answers_are_not_cached(fetcher: Callable[..., HttpFetcher]) -> None:
    """Regression: an error sent with HTTP 200 was remembered for up to an hour."""

    def parse(fetched: Fetched) -> int:
        if fetched.data["value"] == "error":
            raise InvalidResponseError("busy")
        return int(fetched.data["value"])

    subject = fetcher(Server(ok("error"), ok(7)))
    with pytest.raises(InvalidResponseError):
        await subject.get(URL, {}, ttl=3600, parse=parse)
    assert await subject.get(URL, {}, ttl=3600, parse=parse) == 7


async def test_expired_answers_are_deleted(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    subject = fetcher(Server(ok()))
    await get(subject, {"q": "old"})
    clock.now = 11
    await get(subject, {"q": "new"})
    assert len(subject._cache._entries) == 1


@pytest.mark.parametrize("value", ["inf", "nan", "-5"])
async def test_odd_retry_after_values(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock, value: str
) -> None:
    server = Server(httpx.Response(503, headers={"Retry-After": value}), ok())
    await get(fetcher(server), {})
    assert 0 <= clock.sleeps[0] <= 2


async def test_garbled_body_is_a_transit_error(fetcher: Callable[..., HttpFetcher]) -> None:
    broken = httpx.DecodingError("bad gzip")
    with pytest.raises(ProviderUnavailableError):
        await get(fetcher(Server(broken)), {})


async def test_waiting_has_an_overall_limit() -> None:
    """Many callers share one rate limiter. The last ones must not wait forever."""
    http = httpx.AsyncClient(transport=httpx.MockTransport(Server(ok())))
    subject = HttpFetcher(http, RateLimiter(0.001, 1), max_seconds=0.05)
    await get(subject, {"q": 1})
    with pytest.raises(ProviderUnavailableError, match=r"within 0\.05 seconds"):
        await get(subject, {"q": 2})
    await http.aclose()
    with pytest.raises(ConfigurationError, match="closed"):
        await get(subject, {"q": 3})


async def test_concurrent_callers_cannot_share_a_token() -> None:
    """Uses real, short waits: a fake sleep never hands over to the next caller."""
    limiter = RateLimiter(100, 1)
    started = time.monotonic()
    await asyncio.gather(*(limiter.acquire() for _ in range(6)))
    assert time.monotonic() - started >= 0.045

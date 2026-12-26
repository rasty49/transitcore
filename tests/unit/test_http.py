from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest

from tests.conftest import FakeClock
from transitcore.errors import InvalidResponseError, ProviderUnavailableError, RateLimitedError
from transitcore.http import MAX_RETRY_WAIT, HttpFetcher, RateLimiter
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
        httpx.Response(503),
        httpx.Response(429),
        httpx.ConnectTimeout("slow"),
        httpx.ConnectError("down"),
    ],
)
async def test_recovers_from_temporary_failure(
    fetcher: Callable[..., HttpFetcher], failure: Answer
) -> None:
    server = Server(failure, ok())
    assert (await fetcher(server).get_json(URL, {}, ttl=10)).data == {"value": 1}
    assert server.calls == 2


async def test_gives_up_after_all_attempts(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderUnavailableError, match="3 attempt"):
        await fetcher(server).get_json(URL, {}, ttl=10)
    assert server.calls == 3


async def test_client_errors_are_not_retried(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(httpx.Response(400))
    with pytest.raises(ProviderUnavailableError, match="HTTP 400"):
        await fetcher(server).get_json(URL, {}, ttl=10)
    assert server.calls == 1


async def test_waits_grow_but_stay_bounded(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    with pytest.raises(ProviderUnavailableError):
        await fetcher(Server(httpx.Response(500)), max_attempts=4).get_json(URL, {}, ttl=10)
    assert len(clock.sleeps) == 3
    assert all(0 <= wait <= 2**n for n, wait in enumerate(clock.sleeps, start=1))


async def test_retry_after_seconds_is_obeyed(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    server = Server(httpx.Response(429, headers={"Retry-After": "7"}), ok())
    await fetcher(server).get_json(URL, {}, ttl=10)
    assert clock.sleeps == [7.0]


async def test_retry_after_date_is_obeyed(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    date = format_datetime(now_utc() + timedelta(seconds=20), usegmt=True)
    server = Server(httpx.Response(503, headers={"Retry-After": date}), ok())
    await fetcher(server).get_json(URL, {}, ttl=10)
    assert clock.sleeps[0] == pytest.approx(20, abs=2)


async def test_unreadable_retry_after_falls_back_to_backoff(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    server = Server(httpx.Response(503, headers={"Retry-After": "soon"}), ok())
    await fetcher(server).get_json(URL, {}, ttl=10)
    assert 0 <= clock.sleeps[0] <= 2


async def test_long_retry_after_fails_at_once(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock
) -> None:
    wait = MAX_RETRY_WAIT + 1
    server = Server(httpx.Response(429, headers={"Retry-After": str(wait)}))
    with pytest.raises(RateLimitedError) as caught:
        await fetcher(server).get_json(URL, {}, ttl=10)
    assert caught.value.retry_after == wait
    assert (server.calls, clock.sleeps) == (1, [])


async def test_html_error_page_is_an_invalid_response(
    fetcher: Callable[..., HttpFetcher],
) -> None:
    with pytest.raises(InvalidResponseError):
        await fetcher(Server(httpx.Response(200, text="<html>"))).get_json(URL, {}, ttl=10)


async def test_cache_reuses_then_expires(
    fetcher: Callable[..., HttpFetcher], clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Follow the fake clock: real timestamps can be equal within one Windows clock tick.
    start = now_utc()
    monkeypatch.setattr("transitcore.http.now_utc", lambda: start + timedelta(seconds=clock.now))
    server = Server(ok("old"), ok("new"))
    subject = fetcher(server)
    first = await subject.get_json(URL, {"a": 1, "b": 2}, ttl=10)
    clock.now = 9.9
    second = await subject.get_json(URL, {"b": 2, "a": 1}, ttl=10)
    assert server.calls == 1
    assert second.observed_at == first.observed_at == start, (
        "cached data must keep its original age"
    )
    clock.now = 10
    assert (await subject.get_json(URL, {"a": 1, "b": 2}, ttl=10)).data == {"value": "new"}


async def test_changing_a_result_does_not_change_the_cache(
    fetcher: Callable[..., HttpFetcher],
) -> None:
    subject = fetcher(Server(ok()))
    (await subject.get_json(URL, {}, ttl=10)).data["value"] = "changed"
    assert (await subject.get_json(URL, {}, ttl=10)).data == {"value": 1}


async def test_cache_drops_least_recently_used(fetcher: Callable[..., HttpFetcher]) -> None:
    server = Server(ok())
    subject = fetcher(server, cache_entries=2)
    for item in ("a", "b", "a", "c", "a"):  # "c" pushes out "b", not "a"
        await subject.get_json(URL, {"q": item}, ttl=10)
    assert server.calls == 3
    await subject.get_json(URL, {"q": "b"}, ttl=10)
    assert server.calls == 4


async def test_failures_are_not_cached(fetcher: Callable[..., HttpFetcher]) -> None:
    subject = fetcher(Server(httpx.Response(400), ok()))
    with pytest.raises(ProviderUnavailableError):
        await subject.get_json(URL, {}, ttl=10)
    assert (await subject.get_json(URL, {}, ttl=10)).data == {"value": 1}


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
    await subject.get_json(URL, {}, ttl=1)
    assert clock.now == pytest.approx(10)

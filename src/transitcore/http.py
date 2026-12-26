"""Polite HTTP access: cache, then rate limit, then request with retries."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from transitcore.errors import InvalidResponseError, ProviderUnavailableError, RateLimitedError
from transitcore.log import log_event
from transitcore.timeutil import now_utc, to_utc

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_WAIT = 30.0


class RateLimiter:
    """Token bucket: allows short bursts, enforces an average rate."""

    def __init__(
        self,
        rate_per_second: float,
        burst: int,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._rate = rate_per_second
        self._burst = float(burst)
        self._tokens = float(burst)
        self._clock = clock
        self._sleep = sleep
        self._updated = clock()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        # Waiting while holding the lock is deliberate: it keeps callers in order.
        async with self._lock:
            self._refill()
            if self._tokens < 1:
                await self._sleep((1 - self._tokens) / self._rate)
                self._refill()
            self._tokens -= 1

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self._burst, self._tokens + (now - self._updated) * self._rate)
        self._updated = now


@dataclass(frozen=True)
class Fetched:
    """A decoded JSON body and the moment the provider actually sent it."""

    data: Any
    observed_at: datetime


class _TtlCache:
    """Least-recently-used cache with a lifetime per entry. All operations are O(1)."""

    def __init__(self, max_entries: int, clock: Clock) -> None:
        self._max = max_entries
        self._clock = clock
        self._entries: OrderedDict[object, tuple[float, bytes, datetime]] = OrderedDict()

    def get(self, key: object) -> tuple[bytes, datetime] | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires, body, observed_at = entry
        if self._clock() >= expires:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return body, observed_at

    def put(self, key: object, body: bytes, observed_at: datetime, ttl: float) -> None:
        self._entries[key] = (self._clock() + ttl, body, observed_at)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)


class HttpFetcher:
    """Fetches JSON for one provider. Clock and sleep are injectable for fast tests."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        limiter: RateLimiter,
        *,
        max_attempts: int = 3,
        cache_entries: int = 512,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._client = client
        self._limiter = limiter
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._cache = _TtlCache(cache_entries, clock)

    async def get_json(self, url: str, params: Mapping[str, str | int], *, ttl: float) -> Fetched:
        """GET a JSON document, reusing a cached copy younger than ``ttl`` seconds."""
        key = (url, tuple(sorted((name, str(value)) for name, value in params.items())))
        cached = self._cache.get(key)
        if cached is not None:
            body, observed_at = cached
            return Fetched(json.loads(body), observed_at)

        response = await self._request(url, params)
        observed_at = now_utc()
        try:
            data = json.loads(response.content)
        except ValueError as error:
            raise InvalidResponseError(f"{url} did not return JSON") from error
        self._cache.put(key, response.content, observed_at, ttl)
        return Fetched(data, observed_at)

    async def _request(self, url: str, params: Mapping[str, str | int]) -> httpx.Response:
        for attempt in range(1, self._max_attempts + 1):
            await self._limiter.acquire()
            started = time.perf_counter()
            retry_after: float | None = None
            status: int | None = None
            cause: Exception | None = None
            try:
                response = await self._client.get(url, params=dict(params))
            except httpx.TransportError as error:
                problem, cause = f"{type(error).__name__} for {url}", error
            else:
                status = response.status_code
                log_event(
                    logging.DEBUG,
                    "http_response",
                    url=url,
                    status=status,
                    attempt=attempt,
                    seconds=round(time.perf_counter() - started, 3),
                )
                if response.is_success:
                    return response
                problem = f"HTTP {status} from {url}"
                if status not in RETRYABLE_STATUS:
                    raise ProviderUnavailableError(problem)
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))

            too_long = retry_after is not None and retry_after > MAX_RETRY_WAIT
            if attempt == self._max_attempts or too_long:
                if status == 429:
                    raise RateLimitedError(problem, retry_after) from cause
                raise ProviderUnavailableError(f"{problem} after {attempt} attempt(s)") from cause

            # Full jitter: random waits stop many clients from retrying in step.
            wait = retry_after if retry_after is not None else random.uniform(0, 2.0**attempt)
            log_event(
                logging.WARNING, "http_retry", problem=problem, attempt=attempt, wait=round(wait, 2)
            )
            await self._sleep(wait)
        raise AssertionError("unreachable")


def _parse_retry_after(value: str | None) -> float | None:
    """Retry-After is either a number of seconds or an HTTP date."""
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, (to_utc(parsedate_to_datetime(value)) - now_utc()).total_seconds())
    except ValueError:
        return None

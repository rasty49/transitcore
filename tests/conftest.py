from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from transitcore import TransitClient
from transitcore.http import HttpFetcher, RateLimiter
from transitcore.providers import VrrProvider


class FakeEfa:
    """Stands in for the VRR server: queue JSON per endpoint, inspect the requests."""

    def __init__(self) -> None:
        self.answers: dict[str, list[Any]] = {}
        self.requests: list[httpx.Request] = []

    def on(self, endpoint: str, *answers: Any) -> None:
        self.answers[f"XML_{endpoint}"] = list(answers)

    def params(self, index: int = -1) -> dict[str, str]:
        return dict(self.requests[index].url.params)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.answers[request.url.path.rsplit("/", 1)[-1]]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)


@pytest.fixture
def efa() -> FakeEfa:
    return FakeEfa()


@pytest.fixture
async def client(efa: FakeEfa) -> AsyncIterator[TransitClient]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(efa)) as http:
        fetcher = HttpFetcher(http, RateLimiter(1000, 1000))
        async with TransitClient(VrrProvider(fetcher, "https://efa.test/")) as transit:
            yield transit


class FakeClock:
    """Time that only moves when something sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()

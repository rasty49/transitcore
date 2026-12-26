"""The public entry point."""

from __future__ import annotations

from datetime import datetime
from importlib.metadata import version
from types import TracebackType
from typing import Self

import httpx
from pydantic import ValidationError

from transitcore.config import Settings
from transitcore.errors import (
    AmbiguousStopError,
    ConfigurationError,
    InvalidArgumentError,
    StopNotFoundError,
)
from transitcore.http import HttpFetcher, RateLimiter
from transitcore.models import (
    Disruption,
    GeoPoint,
    Journey,
    Stop,
    StopEvent,
    StopEventKind,
    TicketStatus,
)
from transitcore.providers import Capability, DemoProvider, Provider, VrrProvider
from transitcore.timeutil import to_utc

StopLike = Stop | str
"""A stop from a search, a stop ID, or a name that has one clear match."""


class TransitClient:
    """Asks one provider for public transport data.

        async with TransitClient() as client:
            departures = await client.departures("Bochum Hbf")

    ``"vrr"``, the default, asks the live service. ``"demo"`` is an invented town that works
    offline. Pass a ``Provider`` instance to use your own.
    """

    def __init__(self, provider: str | Provider | None = None, *, settings: Settings | None = None):
        self._http: httpx.AsyncClient | None = None
        if isinstance(provider, Provider):
            if settings is not None:
                raise ConfigurationError("Settings have no effect on your own provider")
            self._provider = provider
            return
        try:
            settings = settings or Settings()
        except ValidationError as error:
            raise ConfigurationError(f"Invalid TRANSITCORE_* setting: {error}") from error
        provider = provider or settings.provider
        if provider == "demo":
            self._provider = DemoProvider()
            return
        if provider != "vrr":
            raise ConfigurationError(f"Unknown provider {provider!r}. Available: 'vrr', 'demo'")
        self._http = httpx.AsyncClient(
            timeout=settings.timeout_seconds,
            headers={"User-Agent": _user_agent(settings.contact)},
        )
        fetcher = HttpFetcher(
            self._http,
            RateLimiter(settings.rate_per_second, settings.rate_burst),
            max_attempts=settings.max_attempts,
            max_seconds=settings.max_seconds,
            cache_entries=settings.cache_entries,
        )
        self._provider = VrrProvider(fetcher, settings.vrr_base_url)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def capabilities(self) -> frozenset[Capability]:
        return self._provider.capabilities

    async def search_stations(self, query: str, *, limit: int = 10) -> list[Stop]:
        """Find stops by name, best match first. Returns an empty list if none match."""
        if not query.strip():
            raise InvalidArgumentError("query must not be empty")
        return await self._provider.search_stops(query.strip(), limit=_positive(limit))

    async def nearby(
        self, lat: float, lon: float, *, radius_m: int = 500, limit: int = 10
    ) -> list[Stop]:
        """Find stops around a coordinate, nearest first."""
        try:
            point = GeoPoint(lat=lat, lon=lon)
        except ValidationError as error:
            raise InvalidArgumentError(f"No such place on Earth: {lat}, {lon}") from error
        return await self._provider.nearby_stops(
            point, radius_m=_positive(radius_m), limit=_positive(limit)
        )

    async def departures(
        self, stop: StopLike, *, when: datetime | None = None, limit: int = 20
    ) -> list[StopEvent]:
        """Next departures from a stop. VRR returns at most 40."""
        return await self._stop_events(stop, StopEventKind.DEPARTURE, when, limit)

    async def arrivals(
        self, stop: StopLike, *, when: datetime | None = None, limit: int = 20
    ) -> list[StopEvent]:
        """Next arrivals at a stop. VRR returns at most 40."""
        return await self._stop_events(stop, StopEventKind.ARRIVAL, when, limit)

    async def journeys(
        self,
        origin: StopLike | GeoPoint,
        destination: StopLike | GeoPoint,
        *,
        when: datetime | None = None,
        arrive_by: bool = False,
        limit: int = 3,
        deutschlandticket_only: bool = False,
    ) -> list[Journey]:
        """Plan journeys. ``when`` is the departure time, or arrival with ``arrive_by``.

        ``deutschlandticket_only`` avoids long-distance trains and drops every journey
        that is not clearly covered, including those with an unknown verdict.
        Fewer than ``limit`` journeys may be returned. VRR gives at most nine.
        """
        if arrive_by and when is None:
            raise InvalidArgumentError("arrive_by needs a time in 'when'")
        journeys = await self._provider.journeys(
            await self._place(origin),
            await self._place(destination),
            when=_checked_time(when),
            arrive_by=arrive_by,
            limit=_positive(limit),
            deutschlandticket_only=deutschlandticket_only,
        )
        if deutschlandticket_only:
            journeys = [j for j in journeys if j.deutschlandticket.status is TicketStatus.ELIGIBLE]
        return journeys

    async def disruptions(self, stop: StopLike) -> list[Disruption]:
        """Current messages for a stop, such as closures, works or broken lifts."""
        return await self._provider.disruptions(await self._stop_id(stop))

    async def _stop_events(
        self, stop: StopLike, kind: StopEventKind, when: datetime | None, limit: int
    ) -> list[StopEvent]:
        return await self._provider.stop_events(
            await self._stop_id(stop), kind=kind, when=_checked_time(when), limit=_positive(limit)
        )

    async def _place(self, place: StopLike | GeoPoint) -> str | GeoPoint:
        return place if isinstance(place, GeoPoint) else await self._stop_id(place)

    async def _stop_id(self, stop: StopLike) -> str:
        """Turn a stop, ID or name into an ID. Unclear names raise instead of guessing."""
        if isinstance(stop, Stop):
            if stop.provider != self._provider.name:
                raise InvalidArgumentError(
                    f"{stop.name!r} belongs to provider {stop.provider!r}, "
                    f"but this client uses {self._provider.name!r}"
                )
            return stop.id
        if self._provider.is_stop_id(stop):
            return stop
        matches = await self.search_stations(stop)
        if not matches:
            raise StopNotFoundError(f"No stop found for {stop!r}")
        if not self._provider.is_clear_match(matches, stop):
            raise AmbiguousStopError(stop, matches)
        return matches[0].id


def _user_agent(contact: str) -> str:
    agent = f"TransitCore/{version('transitcore')}"
    return f"{agent} (+{contact})" if contact else agent


def _checked_time(when: datetime | None) -> datetime | None:
    if when is None:
        return None
    if not 2000 <= when.year < 2100:
        raise InvalidArgumentError(f"No timetable covers the year {when.year}")
    try:
        return to_utc(when)
    except ValueError as error:
        raise InvalidArgumentError(str(error)) from error


def _positive(value: int) -> int:
    if value < 1:
        raise InvalidArgumentError("limits and distances must be at least 1")
    return value

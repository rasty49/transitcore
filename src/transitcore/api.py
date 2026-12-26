"""REST interface. Run with ``uvicorn transitcore.api:app``; docs are at ``/docs``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel

from transitcore.client import TransitClient
from transitcore.errors import (
    AmbiguousStopError,
    InvalidArgumentError,
    InvalidResponseError,
    ProviderUnavailableError,
    RateLimitedError,
    StopNotFoundError,
    TransitError,
    UnsupportedCapabilityError,
)
from transitcore.log import configure_json_logging
from transitcore.models import Disruption, Journey, Stop, StopEvent
from transitcore.providers import Capability

# First match wins, so subclasses come before their parents.
_STATUS_CODES: tuple[tuple[type[TransitError], int], ...] = (
    (InvalidArgumentError, 422),
    (StopNotFoundError, 404),
    (AmbiguousStopError, 409),
    (UnsupportedCapabilityError, 501),
    (RateLimitedError, 503),
    (ProviderUnavailableError, 503),
    (InvalidResponseError, 502),
    (TransitError, 500),
)


class ErrorBody(BaseModel):
    error: str
    message: str
    candidates: list[Stop] = []


class ProviderInfo(BaseModel):
    name: str
    capabilities: list[Capability]


def _client(request: Request) -> TransitClient:
    client: TransitClient = request.app.state.client
    return client


Client = Annotated[TransitClient, Depends(_client)]
Limit = Annotated[int, Query(ge=1, le=40)]
StopText = Annotated[str, Query(min_length=1, description="Stop ID or a clear stop name")]
When = Annotated[
    AwareDatetime | None,
    Query(description="ISO 8601 with offset, e.g. 2026-12-28T09:00:00%2B01:00. Default: now"),
]


def create_app(client: TransitClient | None = None) -> FastAPI:
    """Build the app. Tests pass a client with a fake provider."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if client is None:
            configure_json_logging()
        async with client or TransitClient() as active:
            app.state.client = active
            yield

    app = FastAPI(
        title="TransitCore",
        version=version("transitcore"),
        description="Normalised German public transport data. "
        "A delay of `null` means unknown, not on time.",
        lifespan=lifespan,
        responses={code: {"model": ErrorBody} for code in (404, 409, 502, 503)},
    )

    @app.exception_handler(TransitError)
    async def on_transit_error(request: Request, error: TransitError) -> JSONResponse:
        status = next(code for kind, code in _STATUS_CODES if isinstance(error, kind))
        body = ErrorBody(
            error=type(error).__name__,
            message=str(error),
            candidates=error.candidates if isinstance(error, AmbiguousStopError) else [],
        )
        headers = {}
        if isinstance(error, RateLimitedError) and error.retry_after is not None:
            headers["Retry-After"] = str(round(error.retry_after))
        return JSONResponse(body.model_dump(mode="json"), status_code=status, headers=headers)

    @app.get("/health", tags=["service"])
    async def health() -> dict[str, str]:
        """Shows that this service runs. It does not contact the provider."""
        return {"status": "ok"}

    @app.get("/v1/provider", tags=["service"])
    async def provider(client: Client) -> ProviderInfo:
        return ProviderInfo(name=client.provider_name, capabilities=sorted(client.capabilities))

    @app.get("/v1/stops", tags=["stops"])
    async def stops(
        client: Client, query: Annotated[str, Query(min_length=2)], limit: Limit = 10
    ) -> list[Stop]:
        return await client.search_stations(query, limit=limit)

    @app.get("/v1/stops/nearby", tags=["stops"])
    async def nearby(
        client: Client,
        lat: Annotated[float, Query(ge=-90, le=90)],
        lon: Annotated[float, Query(ge=-180, le=180)],
        radius_m: Annotated[int, Query(ge=1, le=5000)] = 500,
        limit: Limit = 10,
    ) -> list[Stop]:
        return await client.nearby(lat, lon, radius_m=radius_m, limit=limit)

    @app.get("/v1/departures", tags=["boards"])
    async def departures(
        client: Client, stop: StopText, when: When = None, limit: Limit = 20
    ) -> list[StopEvent]:
        return await client.departures(stop, when=when, limit=limit)

    @app.get("/v1/arrivals", tags=["boards"])
    async def arrivals(
        client: Client, stop: StopText, when: When = None, limit: Limit = 20
    ) -> list[StopEvent]:
        return await client.arrivals(stop, when=when, limit=limit)

    @app.get("/v1/disruptions", tags=["boards"])
    async def disruptions(client: Client, stop: StopText) -> list[Disruption]:
        return await client.disruptions(stop)

    @app.get("/v1/journeys", tags=["journeys"])
    async def journeys(
        client: Client,
        origin: StopText,
        destination: StopText,
        when: When = None,
        arrive_by: Annotated[bool, Query(description="Treat `when` as the latest arrival")] = False,
        limit: Annotated[int, Query(ge=1, le=6)] = 3,
        deutschlandticket_only: bool = False,
    ) -> list[Journey]:
        return await client.journeys(
            origin,
            destination,
            when=when,
            arrive_by=arrive_by,
            limit=limit,
            deutschlandticket_only=deutschlandticket_only,
        )

    return app


app = create_app()

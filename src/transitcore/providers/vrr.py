"""VRR OpenService (EFA). Covers NRW local transport and rail beyond it.

Terms: https://www.opendata-oepnv.de/ht/de/standards/nutzungsvereinbarung-api
Live queries on behalf of a user only. Systematic retrieval, passing data on and
long-term storage are not allowed, which is why cache lifetimes are short.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, ClassVar

from transitcore.http import Fetched, HttpFetcher
from transitcore.models import (
    Disruption,
    GeoPoint,
    Journey,
    Provenance,
    Stop,
    StopEvent,
    StopEventKind,
)
from transitcore.providers.base import Capability, Provider
from transitcore.providers.vrr_parse import (
    parse_disruptions,
    parse_journeys,
    parse_stop_events,
    parse_stops,
)
from transitcore.timeutil import to_berlin, to_utc

_COMMON: dict[str, str | int] = {
    "outputFormat": "rapidJSON",
    "version": "11.0.6.72",
    "coordOutputFormat": "WGS84[dd.ddddd]",
}
_STOP_ID = re.compile(r"[a-z]{2}:\d+:\d+(:.*)?")
# Observed: the obvious stop for a name scores 917-992, vague matches 180-880.
_CLEAR_MATCH_QUALITY = 900
_MAX_JOURNEY_REQUESTS = 3
_TTL_STOPS = 3600.0
_TTL_LIVE = 20.0
_TTL_DISRUPTIONS = 120.0


class VrrProvider(Provider):
    name: ClassVar[str] = "vrr"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {
            Capability.STOP_SEARCH,
            Capability.NEARBY,
            Capability.STOP_EVENTS,
            Capability.JOURNEYS,
            Capability.DISRUPTIONS,
        }
    )

    def __init__(self, fetcher: HttpFetcher, base_url: str) -> None:
        self._fetcher = fetcher
        self._base_url = base_url.rstrip("/") + "/"

    def is_stop_id(self, text: str) -> bool:
        return _STOP_ID.fullmatch(text) is not None

    def is_clear_match(self, best: Stop, query: str) -> bool:
        good_score = (best.match_quality or 0) >= _CLEAR_MATCH_QUALITY
        return good_score or super().is_clear_match(best, query)

    async def search_stops(self, query: str, *, limit: int) -> list[Stop]:
        fetched = await self._get(
            "XML_STOPFINDER_REQUEST",
            {"type_sf": "any", "name_sf": query, "anyObjFilter_sf": 2},
            ttl=_TTL_STOPS,
        )
        return parse_stops(fetched.data)[:limit]

    async def nearby_stops(self, point: GeoPoint, *, radius_m: int, limit: int) -> list[Stop]:
        fetched = await self._get(
            "XML_COORD_REQUEST",
            {
                "coord": _coordinate(point),
                "inclFilter": 1,
                "type_1": "STOP",
                "radius_1": radius_m,
                "max": limit,
            },
            ttl=_TTL_STOPS,
        )
        stops = parse_stops(fetched.data)
        return sorted(stops, key=lambda stop: stop.distance_m or 0)[:limit]

    async def stop_events(
        self, stop_id: str, *, kind: StopEventKind, when: datetime | None, limit: int
    ) -> list[StopEvent]:
        params: dict[str, str | int] = {
            "type_dm": "any",
            "name_dm": stop_id,
            "mode": "direct",
            "useRealtime": 1,
            "limit": limit,
            "itdDateTimeDepArr": "dep" if kind is StopEventKind.DEPARTURE else "arr",
            **_when_params(when),
        }
        fetched = await self._get("XML_DM_REQUEST", params, ttl=_TTL_LIVE)
        events = parse_stop_events(fetched.data, stop_id, kind, self._provenance(fetched))
        if when is not None:
            earliest = to_utc(when) - timedelta(minutes=1)
            events = [event for event in events if event.time.expected >= earliest]
        return events[:limit]

    async def journeys(
        self,
        origin: str | GeoPoint,
        destination: str | GeoPoint,
        *,
        when: datetime | None,
        arrive_by: bool,
        limit: int,
        local_transport_only: bool,
    ) -> list[Journey]:
        params: dict[str, str | int] = {
            **_place_params("origin", origin),
            **_place_params("destination", destination),
            "calcNumberOfTrips": limit,
            "useRealtime": 1,
            "itdTripDateTimeDepArr": "arr" if arrive_by else "dep",
        }
        if local_transport_only:
            # 14, 15 and 16 are the long-distance rail classes.
            params |= {"excludedMeans": "checkbox"}
            params |= {f"exclMOT_{number}": 1 for number in (14, 15, 16)}
        # EFA returns at most three journeys, sometimes including one just outside the
        # requested time. Ask again from the last departure until the limit is met.
        found: dict[object, Journey] = {}
        start = when
        for _ in range(_MAX_JOURNEY_REQUESTS):
            fetched = await self._get(
                "XML_TRIP_REQUEST2", {**params, **_when_params(start)}, ttl=_TTL_LIVE
            )
            limit_time = to_utc(when) if when is not None else fetched.observed_at
            batch = parse_journeys(fetched.data, self._provenance(fetched))
            before = len(found)
            for journey in batch:
                if _fits(journey, limit_time, arrive_by=arrive_by):
                    found.setdefault(_journey_key(journey), journey)
            departures = [j.departure.planned for j in batch if j.departure is not None]
            exhausted = not departures or (len(found) == before and start is not None)
            if len(found) >= limit or arrive_by or exhausted:
                break
            start = max(departures) + timedelta(minutes=1)
        return list(found.values())[:limit]

    async def disruptions(self, stop_id: str) -> list[Disruption]:
        fetched = await self._get(
            "XML_ADDINFO_REQUEST",
            {"filterPublicationStatus": "current", "itdLPxx_selStop": stop_id},
            ttl=_TTL_DISRUPTIONS,
        )
        return parse_disruptions(fetched.data, self._provenance(fetched))

    async def _get(self, endpoint: str, params: dict[str, str | int], *, ttl: float) -> Fetched:
        fetched = await self._fetcher.get_json(
            self._base_url + endpoint, {**_COMMON, **params}, ttl=ttl
        )
        if not isinstance(fetched.data, dict):
            return Fetched({}, fetched.observed_at)
        return fetched

    def _provenance(self, fetched: Fetched) -> Provenance:
        return Provenance(
            provider=self.name,
            observed_at=fetched.observed_at,
            attribution="Fahrplanauskünfte werden durch den VRR zur Verfügung gestellt. "
            "Alle Angaben ohne Gewähr.",
            source_url="https://www.vrr.de",
            terms_url="https://www.opendata-oepnv.de/ht/de/standards/nutzungsvereinbarung-api",
        )


def _journey_key(journey: Journey) -> object:
    return tuple(
        (leg.line.name if leg.line else None, leg.origin.departure and leg.origin.departure.planned)
        for leg in journey.legs
    )


def _fits(journey: Journey, limit_time: datetime, *, arrive_by: bool) -> bool:
    """Whether a journey can still be caught, or arrives in time with ``arrive_by``."""
    if arrive_by:
        return journey.arrival is None or journey.arrival.planned <= limit_time
    departure = journey.departure
    return departure is None or departure.expected >= limit_time - timedelta(minutes=1)


def _coordinate(point: GeoPoint) -> str:
    return f"{point.lon}:{point.lat}:WGS84[dd.ddddd]"


def _place_params(role: str, place: str | GeoPoint) -> dict[str, Any]:
    if isinstance(place, GeoPoint):
        return {f"type_{role}": "coord", f"name_{role}": _coordinate(place)}
    return {f"type_{role}": "any", f"name_{role}": place}


def _when_params(when: datetime | None) -> dict[str, str | int]:
    """EFA takes German wall-clock time without an offset.

    In the repeated hour when summer time ends, both instants look the same to EFA.
    ``stop_events`` drops results that are too early; journeys cannot be corrected.
    """
    if when is None:
        return {}
    local = to_berlin(when)
    return {"itdDate": f"{local:%Y%m%d}", "itdTime": f"{local:%H%M}"}

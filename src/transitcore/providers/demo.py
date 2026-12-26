"""An invented town with an invented timetable. Works offline.

For first steps, screenshots and tests of applications built on TransitCore. The same
question always gets the same answer. Some trips have no live data, some are late and
some are cancelled, so that an application meets every case.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import cos, hypot, radians
from typing import ClassVar
from zlib import crc32

from transitcore.errors import StopNotFoundError, UnsupportedCapabilityError
from transitcore.models import (
    Disruption,
    EventTime,
    GeoPoint,
    Journey,
    Leg,
    Line,
    Provenance,
    Stop,
    StopCall,
    StopEvent,
    StopEventKind,
    TransportMode,
)
from transitcore.providers.base import Capability, Provider
from transitcore.tickets import judge_journey
from transitcore.timeutil import BERLIN, now_utc, to_berlin, to_utc

# In the North Sea, so nobody mistakes it for a real place.
_PLACES = {
    "Musterstadt Hbf": (54.500, 7.500),
    "Markt": (54.504, 7.506),
    "Universität": (54.511, 7.512),
    "Waldrand": (54.520, 7.520),
    "Neustadt": (54.560, 7.440),
    "Seehafen": (54.640, 7.380),
    "Strand": (54.655, 7.360),
}
_STOPS = {
    name: Stop(
        id=f"de:00000:{number}",
        name=name,
        provider="demo",
        location=GeoPoint(lat=lat, lon=lon),
    )
    for number, (name, (lat, lon)) in enumerate(_PLACES.items(), start=1)
}
_CHANGE = timedelta(minutes=2)
_FIRST, _LAST = time(5), time(23)


@dataclass(frozen=True)
class _Route:
    line: Line
    stops: tuple[tuple[str, int], ...]
    """Stop name and minutes since the start of the trip."""
    every: int
    """Minutes between two trips."""


def _route(line: Line, every: int, *stops: tuple[str, int]) -> tuple[_Route, _Route]:
    end = stops[-1][1]
    back = tuple((name, end - minute) for name, minute in reversed(stops))
    return _Route(line, stops, every), _Route(line, back, every)


_ROUTES = (
    *_route(
        Line(name="T4", mode=TransportMode.TRAM),
        10,
        ("Musterstadt Hbf", 0),
        ("Markt", 4),
        ("Universität", 9),
        ("Waldrand", 15),
    ),
    *_route(
        Line(name="RE1", mode=TransportMode.REGIONAL_RAIL, category="RE"),
        30,
        ("Musterstadt Hbf", 0),
        ("Neustadt", 10),
        ("Seehafen", 22),
    ),
    *_route(
        Line(name="ICE 900", mode=TransportMode.LONG_DISTANCE_RAIL, category="ICE"),
        120,
        ("Musterstadt Hbf", 0),
        ("Seehafen", 14),
    ),
    *_route(Line(name="12", mode=TransportMode.BUS), 20, ("Seehafen", 0), ("Strand", 8)),
)


@dataclass(frozen=True)
class _Trip:
    route: _Route
    start: datetime

    @property
    def _luck(self) -> int:
        return crc32(f"{self.route.line.name} {self.route.stops[0]} {self.start}".encode()) % 10

    @property
    def cancelled(self) -> bool:
        return self._luck == 9

    def time_at(self, index: int) -> EventTime:
        planned = self.start + timedelta(minutes=self.route.stops[index][1])
        if self.cancelled:
            return EventTime(planned=planned, cancelled=True)
        if self._luck < 3:
            return EventTime(planned=planned)  # no live data
        late = timedelta(minutes=3 if self._luck >= 7 else 0)
        return EventTime(planned=planned, predicted=planned + late)


def _trips(around: datetime) -> Iterator[_Trip]:
    """Every trip on the day of ``around`` and on the next one."""
    for offset in (0, 1):
        day = to_berlin(around).date() + timedelta(days=offset)
        first = to_utc(datetime.combine(day, _FIRST, BERLIN))
        last = to_utc(datetime.combine(day, _LAST, BERLIN))
        for route in _ROUTES:
            start = first
            while start <= last:
                yield _Trip(route, start)
                start += timedelta(minutes=route.every)


class DemoProvider(Provider):
    name: ClassVar[str] = "demo"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {
            Capability.STOP_SEARCH,
            Capability.NEARBY,
            Capability.STOP_EVENTS,
            Capability.JOURNEYS,
            Capability.DISRUPTIONS,
        }
    )

    def is_stop_id(self, text: str) -> bool:
        return text.startswith("de:00000:")

    async def search_stops(self, query: str, *, limit: int) -> list[Stop]:
        wanted = query.casefold()
        found = [stop for stop in _STOPS.values() if wanted in stop.name.casefold()]
        return sorted(found, key=lambda stop: len(stop.name))[:limit]

    async def nearby_stops(self, point: GeoPoint, *, radius_m: int, limit: int) -> list[Stop]:
        found = [
            stop.model_copy(update={"distance_m": round(_distance_m(point, stop.location))})
            for stop in _STOPS.values()
            if stop.location is not None
        ]
        close = [stop for stop in found if (stop.distance_m or 0) <= radius_m]
        return sorted(close, key=lambda stop: stop.distance_m or 0)[:limit]

    async def stop_events(
        self, stop_id: str, *, kind: StopEventKind, when: datetime | None, limit: int
    ) -> list[StopEvent]:
        stop, start = _stop(stop_id), when or now_utc()
        departing = kind is StopEventKind.DEPARTURE
        events = []
        for trip in _trips(start):
            names = [name for name, _ in trip.route.stops]
            if stop.name not in names or stop.name == names[-1 if departing else 0]:
                continue
            events.append(
                StopEvent(
                    kind=kind,
                    stop=stop,
                    line=trip.route.line,
                    direction=names[-1 if departing else 0],
                    time=trip.time_at(names.index(stop.name)),
                    provenance=_provenance(),
                )
            )
        events = [event for event in events if event.time.expected >= start]
        return sorted(events, key=lambda event: event.time.expected)[:limit]

    async def journeys(
        self,
        origin: str | GeoPoint,
        destination: str | GeoPoint,
        *,
        when: datetime | None,
        arrive_by: bool,
        limit: int,
        deutschlandticket_only: bool,
    ) -> list[Journey]:
        if isinstance(origin, GeoPoint) or isinstance(destination, GeoPoint):
            raise UnsupportedCapabilityError("The demo plans journeys between its stops only")
        start, end = _stop(origin).name, _stop(destination).name
        if start == end:
            return []
        moment = when or now_utc()
        trips = [
            trip
            for trip in _trips(moment)
            if not trip.cancelled
            and not (deutschlandticket_only and trip.route.line.category == "ICE")
        ]
        earliest = moment - timedelta(hours=4) if arrive_by else moment
        found: list[Journey] = []
        while journey := _earliest_arrival(trips, start, end, earliest):
            assert journey.departure is not None
            assert journey.arrival is not None
            if arrive_by and journey.arrival.expected > moment:
                break
            found.append(journey)
            if len(found) == limit and not arrive_by:
                break
            earliest = journey.departure.expected + timedelta(minutes=1)
        return found[-limit:] if arrive_by else found

    async def disruptions(self, stop_id: str) -> list[Disruption]:
        if _stop(stop_id).name != "Markt":
            return []
        return [
            Disruption(
                id="demo-1",
                title="Lift out of service",
                text="The lift to platform 2 is being repaired.",
                provenance=_provenance(),
            )
        ]


def _earliest_arrival(
    trips: list[_Trip], start: str, end: str, earliest: datetime
) -> Journey | None:
    """Connection scan: walk through all rides in order of departure, keep the best arrival."""
    rides = sorted(
        (
            (trip.time_at(index).expected, trip.time_at(index + 1).expected, number, index)
            for number, trip in enumerate(trips)
            for index in range(len(trip.route.stops) - 1)
        ),
        key=lambda ride: ride[:2],
    )
    arrival = {start: earliest}
    boarded: dict[int, int] = {}
    reached: dict[str, tuple[int, int, int]] = {}
    """Stop name to trip, boarding index and exit index."""
    for departs, arrives, number, index in rides:
        stops = trips[number].route.stops
        here, there = stops[index][0], stops[index + 1][0]
        change = _CHANGE if here in reached else timedelta()
        if number not in boarded and here in arrival and arrival[here] + change <= departs:
            boarded[number] = index
        if number in boarded and (there not in arrival or arrives < arrival[there]):
            arrival[there] = arrives
            reached[there] = (number, boarded[number], index + 1)
    if end not in reached:
        return None
    legs: list[Leg] = []
    place = end
    while place != start:
        number, enter, leave = reached[place]
        legs.insert(0, _leg(trips[number], enter, leave))
        place = trips[number].route.stops[enter][0]
    return Journey(
        legs=tuple(legs), deutschlandticket=judge_journey(legs), provenance=_provenance()
    )


def _leg(trip: _Trip, enter: int, leave: int) -> Leg:
    calls = [
        StopCall(
            stop=_STOPS[name],
            arrival=trip.time_at(index) if index > enter else None,
            departure=trip.time_at(index) if index < leave else None,
        )
        for index, (name, _) in enumerate(trip.route.stops[: leave + 1])
        if index >= enter
    ]
    minutes = trip.route.stops[leave][1] - trip.route.stops[enter][1]
    return Leg(
        line=trip.route.line,
        direction=trip.route.stops[-1][0],
        origin=calls[0],
        destination=calls[-1],
        intermediate_stops=tuple(calls[1:-1]),
        duration=timedelta(minutes=minutes),
    )


def _stop(stop_id: str) -> Stop:
    for stop in _STOPS.values():
        if stop.id == stop_id:
            return stop
    raise StopNotFoundError(f"The demo has no stop {stop_id!r}")


def _distance_m(point: GeoPoint, other: GeoPoint | None) -> float:
    assert other is not None
    x = (other.lon - point.lon) * cos(radians(point.lat))
    return hypot(x, other.lat - point.lat) * 111_195


def _provenance() -> Provenance:
    return Provenance(
        provider="demo",
        observed_at=now_utc(),
        attribution="Invented demo data. No such trains exist.",
        source_url="https://example.org/demo",
        terms_url="https://example.org/demo",
    )

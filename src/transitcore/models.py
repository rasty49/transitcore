"""Provider-independent data models.

All models are immutable. All times are timezone-aware and stored in UTC.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, computed_field

from transitcore.timeutil import to_utc

UtcDatetime = Annotated[AwareDatetime, AfterValidator(to_utc)]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)


class TransportMode(StrEnum):
    LONG_DISTANCE_RAIL = "long_distance_rail"
    REGIONAL_RAIL = "regional_rail"
    SUBURBAN_RAIL = "suburban_rail"
    SUBWAY = "subway"
    TRAM = "tram"
    BUS = "bus"
    COMMUNITY_BUS = "community_bus"
    """Run by volunteers ("Bürgerbus"), often with its own fares."""
    RAIL_REPLACEMENT = "rail_replacement"
    ON_DEMAND = "on_demand"
    CABLE = "cable"
    FERRY = "ferry"
    FLIGHT = "flight"
    OTHER = "other"


class TimeStatus(StrEnum):
    """How much we know about an event time."""

    SCHEDULED = "scheduled"
    """Only the timetable is known. This does not mean the vehicle is on time."""
    PREDICTED = "predicted"
    """The provider sent a live estimate."""
    ACTUAL = "actual"
    """The provider confirmed that the event happened at this time."""
    CANCELLED = "cancelled"


class Provenance(_Model):
    """Where a record came from and when the provider was asked."""

    provider: str
    observed_at: UtcDatetime
    """When the provider answered. A cached record keeps the original time."""
    attribution: str
    """Show this text next to the data."""
    source_url: str
    terms_url: str


class GeoPoint(_Model):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Stop(_Model):
    id: str
    name: str
    provider: str
    """Which provider the ID belongs to. IDs of different providers do not mix."""
    location: GeoPoint | None = None
    modes: frozenset[TransportMode] = frozenset()
    match_quality: int | None = None
    """Provider-specific search score. Only comparable within one search."""
    distance_m: float | None = None
    """Distance from the search point, set by nearby searches."""


class Operator(_Model):
    id: str | None = None
    name: str


class Line(_Model):
    name: str
    mode: TransportMode
    category: str | None = None
    """Train category such as RE, S or ICE. Rail only."""
    trip_number: str | None = None
    operator: Operator | None = None


class EventTime(_Model):
    """One arrival or departure time, keeping timetable and live data apart."""

    planned: UtcDatetime
    predicted: UtcDatetime | None = None
    """Live estimate. ``None`` means there is no live data."""
    actual: UtcDatetime | None = None
    """Confirmed time. No provider supplies it yet."""
    cancelled: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> TimeStatus:
        if self.cancelled:
            return TimeStatus.CANCELLED
        if self.actual is not None:
            return TimeStatus.ACTUAL
        if self.predicted is not None:
            return TimeStatus.PREDICTED
        return TimeStatus.SCHEDULED

    @property
    def expected(self) -> datetime:
        """Best available time: actual, else predicted, else planned."""
        return self.actual or self.predicted or self.planned

    @computed_field  # type: ignore[prop-decorator]
    @property
    def delay(self) -> timedelta | None:
        """Deviation from plan. ``None`` means unknown or cancelled, never "on time"."""
        if self.status in (TimeStatus.SCHEDULED, TimeStatus.CANCELLED):
            return None
        return self.expected - self.planned


class DisruptionPeriod(_Model):
    start: UtcDatetime | None = None
    end: UtcDatetime | None = None


class Disruption(_Model):
    id: str
    title: str
    text: str = ""
    kind: str | None = None
    priority: str | None = None
    periods: tuple[DisruptionPeriod, ...] = ()
    url: str | None = None
    provenance: Provenance


class StopEventKind(StrEnum):
    DEPARTURE = "departure"
    ARRIVAL = "arrival"


class StopEvent(_Model):
    """One row of a departure or arrival board."""

    kind: StopEventKind
    stop: Stop
    line: Line
    direction: str | None = None
    """Destination for departures, origin for arrivals."""
    time: EventTime
    planned_platform: str | None = None
    platform: str | None = None
    disruptions: tuple[Disruption, ...] = ()
    provenance: Provenance


class StopCall(_Model):
    """A vehicle calling at a stop. A missing arrival or departure stays ``None``."""

    stop: Stop
    arrival: EventTime | None = None
    departure: EventTime | None = None
    planned_platform: str | None = None
    platform: str | None = None


class TicketStatus(StrEnum):
    ELIGIBLE = "eligible"
    NOT_ELIGIBLE = "not_eligible"
    UNKNOWN = "unknown"


class TicketVerdict(_Model):
    status: TicketStatus
    reason: str


class Leg(_Model):
    """Part of a journey. ``line`` is ``None`` for walking."""

    line: Line | None
    direction: str | None = None
    origin: StopCall
    destination: StopCall
    intermediate_stops: tuple[StopCall, ...] = ()
    distance_m: float | None = None
    duration: timedelta
    disruptions: tuple[Disruption, ...] = ()

    @property
    def is_walk(self) -> bool:
        return self.line is None

    @property
    def cancelled(self) -> bool:
        times = (self.origin.departure, self.destination.arrival)
        return any(time is not None and time.cancelled for time in times)


class Journey(_Model):
    legs: tuple[Leg, ...] = Field(min_length=1)
    deutschlandticket: TicketVerdict
    provenance: Provenance

    @property
    def transit_legs(self) -> tuple[Leg, ...]:
        return tuple(leg for leg in self.legs if not leg.is_walk)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def transfers(self) -> int:
        return max(0, len(self.transit_legs) - 1)

    @property
    def departure(self) -> EventTime | None:
        return self.legs[0].origin.departure

    @property
    def arrival(self) -> EventTime | None:
        return self.legs[-1].destination.arrival

    @computed_field  # type: ignore[prop-decorator]
    @property
    def duration(self) -> timedelta | None:
        """Expected door-to-door time, using live estimates where available."""
        if self.departure is None or self.arrival is None:
            return None
        return self.arrival.expected - self.departure.expected

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cancelled(self) -> bool:
        return any(leg.cancelled for leg in self.legs)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_missed_connection(self) -> bool:
        """True if live estimates say a leg arrives after the next one has left."""
        for current, following in zip(self.legs, self.legs[1:], strict=False):
            arrival, departure = current.destination.arrival, following.origin.departure
            if arrival and departure and arrival.expected > departure.expected:
                return True
        return False

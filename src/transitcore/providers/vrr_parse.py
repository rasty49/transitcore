"""Turns VRR EFA ("rapidJSON") documents into TransitCore models. No I/O here.

Behaviour of the API that shaped this module, observed on 2026-12-26:

* Errors arrive with HTTP 200 and a ``systemMessages`` entry.
* Successful stop searches also carry error -8011 with empty text, so a message only
  counts as an error when the expected result is missing.
* A departure request for an unknown stop returns unrelated fuzzy matches.
* ``trainType`` is wrong for some trams and subways, so it is used for rail only.
* Trips without live tracking still carry an "estimated" time copied from the plan.
  Only records flagged as monitored count as predictions.
* Live times are estimates. Nothing marks them as confirmed, so ``actual`` stays empty.
"""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from transitcore.errors import InvalidResponseError, StopNotFoundError
from transitcore.log import log_event
from transitcore.models import (
    Disruption,
    DisruptionPeriod,
    EventTime,
    GeoPoint,
    Journey,
    Leg,
    Line,
    Operator,
    Provenance,
    Stop,
    StopCall,
    StopEvent,
    StopEventKind,
    TransportMode,
)
from transitcore.tickets import judge_journey

PROVIDER = "vrr"
_NO_MATCH = -8020
_MULTIPLE_MATCHES = -8011
_FOOTPATH_CLASSES = frozenset({99, 100})

# EFA product classes. 11 ("other") and unknown numbers fall back to OTHER.
MODES: dict[int, TransportMode] = {
    0: TransportMode.REGIONAL_RAIL,
    1: TransportMode.SUBURBAN_RAIL,
    2: TransportMode.SUBWAY,
    3: TransportMode.SUBWAY,
    4: TransportMode.TRAM,
    5: TransportMode.BUS,
    6: TransportMode.BUS,
    7: TransportMode.BUS,
    8: TransportMode.CABLE,
    9: TransportMode.FERRY,
    10: TransportMode.ON_DEMAND,
    12: TransportMode.FLIGHT,
    13: TransportMode.REGIONAL_RAIL,
    14: TransportMode.LONG_DISTANCE_RAIL,
    15: TransportMode.LONG_DISTANCE_RAIL,
    16: TransportMode.LONG_DISTANCE_RAIL,
    17: TransportMode.RAIL_REPLACEMENT,
    19: TransportMode.BUS,
}
_RAIL = frozenset(
    {TransportMode.REGIONAL_RAIL, TransportMode.SUBURBAN_RAIL, TransportMode.LONG_DISTANCE_RAIL}
)

Json = dict[str, Any]


def parse_stops(data: Json) -> list[Stop]:
    """Stops from a search or nearby request, best match first."""
    locations = data.get("locations")
    if locations is None:
        _raise_for_message(data)
        return []
    stops = _parse_each([loc for loc in locations if loc.get("type") == "stop"], _stop)
    return sorted(stops, key=lambda stop: -(stop.match_quality or 0))


def parse_stop_events(
    data: Json, stop_id: str, kind: StopEventKind, provenance: Provenance
) -> list[StopEvent]:
    events = data.get("stopEvents")
    if events is None:
        # Either nothing runs, or EFA did not know the ID and returned lookalikes.
        if any(loc.get("id") == stop_id for loc in data.get("locations", [])):
            return []
        raise StopNotFoundError(f"VRR does not know the stop {stop_id!r}")
    return _parse_each(events, lambda event: _stop_event(event, kind, provenance))


def parse_journeys(data: Json, provenance: Provenance) -> list[Journey]:
    journeys = data.get("journeys")
    if journeys is None:
        _raise_for_message(data)
        return []
    return _parse_each(journeys, lambda journey: _journey(journey, provenance))


def parse_disruptions(data: Json, provenance: Provenance) -> list[Disruption]:
    infos = data.get("infos") or {}
    current = infos.get("current", []) if isinstance(infos, dict) else infos
    return _parse_each(current, lambda info: _disruption(info, provenance))


def _raise_for_message(data: Json) -> None:
    """Explain a missing result. Returns silently when it just means "nothing found"."""
    errors = [m for m in data.get("systemMessages") or [] if m.get("type") == "error"]
    codes = {message.get("code") for message in errors}
    texts = "; ".join(f"{message.get('code')} {message.get('text', '')}" for message in errors)
    if _MULTIPLE_MATCHES in codes:
        # We always send IDs or coordinates, so "multiple matches" means an unknown ID.
        raise StopNotFoundError(f"VRR could not resolve a location ({texts.strip()})")
    if codes and codes != {_NO_MATCH}:
        raise InvalidResponseError(f"VRR reported an error: {texts}")
    if not errors:
        raise InvalidResponseError("VRR response contains neither a result nor an error")


def _parse_each[T](items: Iterable[Json], parse: Callable[[Json], T]) -> list[T]:
    """Parse items one by one so a single malformed record does not hide the rest."""
    parsed: list[T] = []
    failure: Exception | None = None
    for item in items:
        try:
            parsed.append(parse(item))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
            failure = error
            log_event(logging.WARNING, "record_skipped", provider=PROVIDER, error=repr(error))
    if failure is not None and not parsed:
        raise InvalidResponseError("No record in the VRR response could be read") from failure
    return parsed


def _stop(location: Json) -> Stop:
    # A platform is part of a stop. Users think in stops, so use the parent.
    parent = location.get("parent") or {}
    if location.get("type") == "platform" and parent.get("type") == "stop":
        coord = parent.get("coord") or location.get("coord")
        return _stop({**parent, "coord": coord, "productClasses": location.get("productClasses")})
    coord = location.get("coord")
    point = GeoPoint(lat=coord[0], lon=coord[1]) if coord else None
    classes = location.get("productClasses") or []
    distance = (location.get("properties") or {}).get("distance")
    return Stop(
        id=location.get("id") or (f"coord:{point.lat},{point.lon}" if point else ""),
        name=_stop_name(location),
        provider=PROVIDER,
        location=point,
        modes=frozenset(MODES.get(number, TransportMode.OTHER) for number in classes),
        match_quality=location.get("matchQuality"),
        distance_m=float(distance) if distance is not None else None,
    )


def _stop_name(location: Json) -> str:
    """EFA spells one stop as "Hbf", "Bochum, Hbf" or "Bochum Hbf". Use the last form."""
    name: str = location["name"]
    town = (location.get("parent") or {}).get("name")
    if not town:
        return name
    local = name.removeprefix(f"{town}, ").strip()
    return local if local.startswith(town) else f"{town} {local}"


def _line(transportation: Json) -> Line:
    product_class = transportation["product"]["class"]
    mode = MODES.get(product_class, TransportMode.OTHER)
    properties = transportation.get("properties") or {}
    is_rail = mode in _RAIL
    number = transportation.get("disassembledName") or transportation.get("number")
    category = properties.get("trainType") if is_rail else None
    if category and number and number.isdigit():
        number = f"{category} {number}"
    operator = transportation.get("operator") or {}
    return Line(
        name=number or transportation.get("name") or "",
        mode=mode,
        category=category,
        trip_number=properties.get("trainNumber") if is_rail else None,
        operator=Operator(id=operator.get("id"), name=operator["name"])
        if operator.get("name")
        else None,
    )


def _is_cancelled(record: Json) -> bool:
    """No cancellation was seen while testing live, so accept both known spellings."""
    statuses = record.get("realtimeStatus") or []
    return record.get("isCancelled") is True or any("CANCELLED" in s for s in statuses)


def _is_monitored(record: Json) -> bool:
    statuses = record.get("realtimeStatus") or []
    return record.get("isRealtimeControlled") is True or "MONITORED" in statuses


def _event_time(
    record: Json, prefix: str, *, monitored: bool, cancelled: bool = False
) -> EventTime | None:
    planned = record.get(f"{prefix}TimePlanned")
    if planned is None:
        return None
    predicted = record.get(f"{prefix}TimeEstimated") if monitored else None
    return EventTime(
        planned=datetime.fromisoformat(planned),
        predicted=datetime.fromisoformat(predicted) if predicted else None,
        cancelled=cancelled or _is_cancelled(record),
    )


def _platforms(location: Json) -> tuple[str | None, str | None]:
    properties = location.get("properties") or {}
    planned = properties.get("plannedPlatformName") or None
    return planned, properties.get("platformName") or planned


def _stop_event(event: Json, kind: StopEventKind, provenance: Provenance) -> StopEvent:
    time = _event_time(event, kind.value, monitored=_is_monitored(event))
    if time is None:
        raise ValueError(f"{kind} without a planned time")
    transportation = event["transportation"]
    other_end = "destination" if kind is StopEventKind.DEPARTURE else "origin"
    planned_platform, platform = _platforms(event["location"])
    return StopEvent(
        kind=kind,
        stop=_stop(event["location"]),
        line=_line(transportation),
        direction=(transportation.get(other_end) or {}).get("name"),
        time=time,
        planned_platform=planned_platform,
        platform=platform,
        disruptions=tuple(_disruption(info, provenance) for info in event.get("infos") or []),
        provenance=provenance,
    )


def _stop_call(record: Json, *, monitored: bool, cancelled: bool) -> StopCall:
    planned_platform, platform = _platforms(record)
    return StopCall(
        stop=_stop(record),
        arrival=_event_time(record, "arrival", monitored=monitored, cancelled=cancelled),
        departure=_event_time(record, "departure", monitored=monitored, cancelled=cancelled),
        planned_platform=planned_platform,
        platform=platform,
    )


def _leg(record: Json, provenance: Provenance) -> Leg:
    transportation = record.get("transportation") or {}
    product_class = (transportation.get("product") or {}).get("class")
    walking = product_class is None or product_class in _FOOTPATH_CLASSES
    # Live and cancellation flags sit on the leg and apply to all of its stops.
    monitored, cancelled = _is_monitored(record), _is_cancelled(record)

    def call(stop: Json) -> StopCall:
        return _stop_call(stop, monitored=monitored, cancelled=cancelled)

    sequence = record.get("stopSequence") or []
    return Leg(
        line=None if walking else _line(transportation),
        direction=(transportation.get("destination") or {}).get("name"),
        origin=call(record["origin"]),
        destination=call(record["destination"]),
        intermediate_stops=() if walking else tuple(call(stop) for stop in sequence[1:-1]),
        distance_m=record.get("distance"),
        duration=timedelta(seconds=record["duration"]),
        disruptions=tuple(_disruption(info, provenance) for info in record.get("infos") or []),
    )


def _journey(record: Json, provenance: Provenance) -> Journey:
    legs = tuple(_leg(leg, provenance) for leg in record["legs"])
    return Journey(legs=legs, deutschlandticket=judge_journey(legs), provenance=provenance)


def _disruption(info: Json, provenance: Provenance) -> Disruption:
    link = (info.get("infoLinks") or [{}])[0]
    validity = (info.get("timestamps") or {}).get("validity") or []
    return Disruption(
        id=info["id"],
        title=_plain_text(link.get("title") or link.get("subtitle") or link.get("urlText") or ""),
        text=_plain_text(link.get("content") or ""),
        kind=info.get("type"),
        priority=info.get("priority"),
        periods=tuple(
            DisruptionPeriod(start=period.get("from"), end=period.get("to")) for period in validity
        ),
        url=link.get("url") or None,
        provenance=provenance,
    )


def _plain_text(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()

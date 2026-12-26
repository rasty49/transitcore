from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from transitcore.models import (
    EventTime,
    Leg,
    Line,
    Operator,
    Stop,
    StopCall,
    TicketStatus,
    TransportMode,
)
from transitcore.tickets import judge_journey, judge_leg

AFTER_CHANGE = datetime(2026, 12, 20, 12, tzinfo=UTC)
BEFORE_CHANGE = datetime(2026, 12, 12, 12, tzinfo=UTC)


def make_leg(
    mode: TransportMode | None = TransportMode.REGIONAL_RAIL,
    category: str | None = None,
    *,
    ends: tuple[str, str] = ("Bochum Hbf", "Essen Hbf"),
    day: datetime = AFTER_CHANGE,
    operator: str | None = None,
    country: str = "de",
) -> Leg:
    def call(name: str) -> StopCall:
        stop = Stop(id=f"{country}:1:{name}", name=name, provider="test")
        return StopCall(stop=stop, departure=EventTime(planned=day), arrival=EventTime(planned=day))

    line = (
        Line(
            name=category or "X",
            mode=mode,
            category=category,
            operator=Operator(name=operator) if operator else None,
        )
        if mode
        else None
    )
    return Leg(
        line=line, origin=call(ends[0]), destination=call(ends[1]), duration=timedelta(hours=1)
    )


@pytest.mark.parametrize(
    ("leg", "expected"),
    [
        (make_leg(None), "eligible"),
        (make_leg(TransportMode.REGIONAL_RAIL, "RE"), "eligible"),
        (make_leg(TransportMode.SUBWAY), "eligible"),
        (make_leg(TransportMode.LONG_DISTANCE_RAIL, "ICE"), "not_eligible"),
        (make_leg(TransportMode.REGIONAL_RAIL, "IC"), "not_eligible"),
        (make_leg(TransportMode.REGIONAL_RAIL, operator="FlixTrain"), "not_eligible"),
        (make_leg(TransportMode.FLIGHT), "not_eligible"),
        (make_leg(TransportMode.ON_DEMAND), "unknown"),
        (make_leg(TransportMode.RAIL_REPLACEMENT), "unknown"),
        (make_leg(TransportMode.OTHER), "unknown"),
        (make_leg(TransportMode.REGIONAL_RAIL), "unknown"),
        (make_leg(TransportMode.COMMUNITY_BUS), "unknown"),
        (make_leg(TransportMode.REGIONAL_RAIL, "RE", country="nl"), "unknown"),
    ],
)
def test_leg_rules(leg: Leg, expected: str) -> None:
    verdict = judge_leg(leg)
    assert verdict.status == expected
    assert verdict.reason


@pytest.mark.parametrize(
    ("day", "expected"), [(BEFORE_CHANGE, "unknown"), (AFTER_CHANGE, "not_eligible")]
)
def test_reported_exception_expires(day: datetime, expected: str) -> None:
    """Dortmund to Dillenburg reportedly ended with the change on 13 December 2026."""
    ends = ("Dortmund Hbf", "Siegen Hbf")
    leg = make_leg(TransportMode.LONG_DISTANCE_RAIL, "IC", ends=ends, day=day)
    assert judge_leg(leg).status == expected


def test_crossing_the_border_is_unknown() -> None:
    leg = make_leg(category="RE")
    abroad = leg.destination.model_copy(
        update={"stop": Stop(id="nl:1:Venlo", name="Venlo", provider="test")}
    )
    assert judge_leg(leg.model_copy(update={"destination": abroad})).status == "unknown"


def test_validity_uses_the_german_date() -> None:
    late_evening_utc = datetime(2026, 12, 12, 23, 30, tzinfo=UTC)  # already 13 December in Berlin
    ends = ("Dortmund Hbf", "Siegen Hbf")
    leg = make_leg(TransportMode.LONG_DISTANCE_RAIL, "IC", ends=ends, day=late_evening_utc)
    assert judge_leg(leg).status is TicketStatus.NOT_ELIGIBLE


def test_exception_needs_both_ends_and_the_category() -> None:
    def status(category: str, destination: str) -> str:
        ends = ("Stuttgart Hbf", destination)
        return judge_leg(make_leg(TransportMode.LONG_DISTANCE_RAIL, category, ends=ends)).status

    assert status("IC", "Konstanz") == "unknown"
    assert status("IC", "Ulm Hbf") == "not_eligible"
    assert status("ICE", "Konstanz") == "not_eligible"


def test_journey_takes_the_worst_leg() -> None:
    good = make_leg(category="RE")
    unclear = make_leg(TransportMode.ON_DEMAND)
    bad = make_leg(TransportMode.LONG_DISTANCE_RAIL, "ICE")
    assert judge_journey([good, good]).status is TicketStatus.ELIGIBLE
    assert judge_journey([good, unclear]).status is TicketStatus.UNKNOWN
    assert judge_journey([unclear, bad, good]).status is TicketStatus.NOT_ELIGIBLE

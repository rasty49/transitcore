from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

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

CHECKED_DAY = datetime(2026, 12, 20, 12, tzinfo=UTC)


def make_leg(
    mode: TransportMode | None = TransportMode.REGIONAL_RAIL,
    category: str | None = None,
    *,
    ends: tuple[str, str] = ("Bochum Hbf", "Essen Hbf"),
    day: datetime = CHECKED_DAY,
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


def long_distance(category: str | None, start: str, end: str, **values: Any) -> str:
    mode = values.pop("mode", TransportMode.LONG_DISTANCE_RAIL)
    return judge_leg(make_leg(mode, category, ends=(start, end), **values)).status


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("Dortmund Hbf", "Siegen Hbf", "eligible"),
        ("Siegen-Weidenau", "Dortmund Hbf", "eligible"),
        ("Stuttgart Hbf", "Konstanz", "eligible"),
        ("Stuttgart Hbf", "Singen (Hohentwiel)", "eligible"),
        ("Rostock Hbf", "Hamburg Hbf", "eligible"),
        ("Rostock Hbf", "Stralsund Hbf", "eligible"),
        ("Bremen Hbf", "Norddeich Mole", "eligible"),
        ("Bremen Hbf", "Emden Außenhafen", "eligible"),
        ("Erfurt Hbf", "Gera Hbf", "eligible"),
        # Named in section 3.1, but excluded by footnote 2 in section 3.3.
        ("Dortmund Hbf", "Dillenburg", "unknown"),
        ("Dresden Hbf", "Chemnitz Hbf", "unknown"),
        ("Lübeck Hbf", "Hamburg Hbf", "unknown"),
        # Only one end is on a released section, or they are on different ones.
        ("Dortmund Hbf", "Frankfurt (Main) Hbf", "not_eligible"),
        ("Dortmund Hbf", "Stuttgart Hbf", "not_eligible"),
        ("Stuttgart Hbf", "Ulm Hbf", "not_eligible"),
        # Names that only look alike.
        ("Hamburg Hbf", "Hamburg-Harburg", "not_eligible"),
        ("Bremen Hbf", "Nordenham", "not_eligible"),
        ("Bochum Hbf", "Essen Hbf", "not_eligible"),
    ],
)
def test_released_sections_of_the_tariff(start: str, end: str, expected: str) -> None:
    assert long_distance("IC", start, end) == expected


def test_only_the_released_trains_count() -> None:
    ends = ("Rostock Hbf", "Stralsund Hbf")
    assert long_distance("ICE", *ends) == "unknown"
    assert long_distance(None, *ends) == "unknown"
    assert long_distance("EC", *ends) == "not_eligible"
    assert long_distance("IC", *ends, operator="Flix SE") == "not_eligible"


def test_long_distance_companies_with_regional_names() -> None:
    """The tariff excludes them "regardless of the category", for example RE."""
    values = {"mode": TransportMode.REGIONAL_RAIL, "operator": "DB Fernverkehr AG"}
    assert long_distance("RE", "Bochum Hbf", "Essen Hbf", **values) == "not_eligible"
    assert long_distance("RE", "Dortmund Hbf", "Siegen Hbf", **values) == "eligible"


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 7, 22, 30, tzinfo=UTC), "unknown"),
        (datetime(2026, 12, 7, 23, 30, tzinfo=UTC), "eligible"),  # 8 December in Germany
        (datetime(2027, 12, 11, 22, 30, tzinfo=UTC), "eligible"),
        (datetime(2027, 12, 11, 23, 30, tzinfo=UTC), "unknown"),
    ],
)
def test_the_tariff_counts_only_for_dates_it_was_checked_for(
    moment: datetime, expected: str
) -> None:
    assert long_distance("IC", "Dortmund Hbf", "Siegen Hbf", day=moment) == expected


def test_dortmund_to_siegen_did_not_end_in_december_2026() -> None:
    """Regression: press reports said so. The official tariff still lists the section."""
    after = datetime(2026, 12, 20, 12, tzinfo=UTC)
    assert long_distance("IC", "Dortmund Hbf", "Siegen Hbf", day=after) == "eligible"


def test_crossing_the_border_is_unknown() -> None:
    leg = make_leg(category="RE")
    abroad = leg.destination.model_copy(
        update={"stop": Stop(id="nl:1:Venlo", name="Venlo", provider="test")}
    )
    assert judge_leg(leg.model_copy(update={"destination": abroad})).status == "unknown"


def test_journey_takes_the_worst_leg() -> None:
    good = make_leg(category="RE")
    unclear = make_leg(TransportMode.ON_DEMAND)
    bad = make_leg(TransportMode.LONG_DISTANCE_RAIL, "ICE")
    assert judge_journey([good, good]).status is TicketStatus.ELIGIBLE
    assert judge_journey([good, unclear]).status is TicketStatus.UNKNOWN
    assert judge_journey([unclear, bad, good]).status is TicketStatus.NOT_ELIGIBLE

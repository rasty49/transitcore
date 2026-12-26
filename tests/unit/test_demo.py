"""The demo town. These rules must hold for any provider, so they check journeys in detail."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from transitcore import TimeStatus, TransitClient
from transitcore.cli import main
from transitcore.errors import StopNotFoundError, UnsupportedCapabilityError

WHEN = datetime(2027, 1, 9, 9, 0, tzinfo=UTC)


async def test_same_question_same_answer_and_every_kind_of_time() -> None:
    async with TransitClient("demo") as client:
        board = await client.departures("Musterstadt Hbf", when=WHEN, limit=40)
        again = await client.departures("Musterstadt Hbf", when=WHEN, limit=40)
    assert [item.time for item in board] == [item.time for item in again]
    assert [item.time.expected for item in board] == sorted(item.time.expected for item in board)
    assert {item.time.status for item in board} == {
        TimeStatus.SCHEDULED,
        TimeStatus.PREDICTED,
        TimeStatus.CANCELLED,
    }
    assert "Invented" in board[0].provenance.attribution


@pytest.mark.parametrize("arrive_by", [False, True])
@pytest.mark.parametrize(("start", "end"), [("Waldrand", "Strand"), ("Strand", "Markt")])
async def test_journeys_are_possible(start: str, end: str, arrive_by: bool) -> None:
    async with TransitClient("demo") as client:
        found = await client.journeys(start, end, when=WHEN, arrive_by=arrive_by)
    assert len(found) == 3
    for journey in found:
        assert journey.departure is not None
        assert journey.arrival is not None
        assert not journey.cancelled
        assert not journey.has_missed_connection
        assert journey.legs[0].origin.stop.name == start
        assert journey.legs[-1].destination.stop.name == end
        for leg, following in zip(journey.legs, journey.legs[1:], strict=False):
            assert leg.destination.stop == following.origin.stop
        if arrive_by:
            assert journey.arrival.expected <= WHEN
        else:
            assert journey.departure.expected >= WHEN


async def test_no_faster_journey_exists() -> None:
    """Compares the connection scan with every direct tram."""
    async with TransitClient("demo") as client:
        (best,) = await client.journeys("Waldrand", "Markt", when=WHEN, limit=1)
        trams = await client.departures("Waldrand", when=WHEN, limit=40)
    first = next(tram for tram in trams if tram.time.status is not TimeStatus.CANCELLED)
    assert best.arrival is not None
    assert best.arrival.planned == first.time.planned + timedelta(minutes=11)


async def test_ticket_filter() -> None:
    async with TransitClient("demo") as client:
        fast = await client.journeys("Musterstadt Hbf", "Seehafen", when=WHEN, limit=6)
        covered = await client.journeys(
            "Musterstadt Hbf", "Seehafen", when=WHEN, limit=6, deutschlandticket_only=True
        )
    assert {journey.deutschlandticket.status for journey in fast} == {"eligible", "not_eligible"}
    assert {journey.deutschlandticket.status for journey in covered} == {"eligible"}


async def test_search_nearby_disruptions_and_limits() -> None:
    async with TransitClient("demo") as client:
        assert [stop.name for stop in await client.search_stations("musterstadt")] == [
            "Musterstadt Hbf"
        ]
        near = await client.nearby(54.504, 7.506, radius_m=1000)
        assert [stop.name for stop in near] == ["Markt", "Musterstadt Hbf", "Universität"]
        assert len(await client.disruptions("Markt")) == 1
        assert await client.disruptions("Strand") == []
        assert await client.journeys("Markt", "Markt", when=WHEN) == []
        with pytest.raises(StopNotFoundError):
            await client.departures("de:00000:99")
        with pytest.raises(UnsupportedCapabilityError):
            await client.journeys(near[0], near[0].location, when=WHEN)  # type: ignore[arg-type]


def test_command_line_works_offline(capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["--provider", "demo", "--when", "2027-01-09T10:00"]
    assert main(["departures", "Markt", *arguments]) == 0
    assert "T4" in capsys.readouterr().out

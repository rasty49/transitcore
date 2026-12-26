"""Real requests to VRR. Run by hand: ``uv run pytest -m live``. Never run in CI.

These check that the synthetic payloads still match reality. About ten requests.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from transitcore import TimeStatus, TransitClient
from transitcore.errors import StopNotFoundError
from transitcore.timeutil import now_utc

pytestmark = pytest.mark.live
BOCHUM = "de:05911:5194"


async def test_bochum_boards_and_search() -> None:
    async with TransitClient("vrr") as client:
        stations = await client.search_stations("Bochum Hbf")
        assert (stations[0].id, stations[0].name) == (BOCHUM, "Bochum Hbf")
        departures = await client.departures(stations[0])
        arrivals = await client.arrivals(stations[0], limit=5)
        nearby = await client.nearby(51.4786, 7.2236)
    assert departures
    assert arrivals
    assert any(item.time.status is TimeStatus.PREDICTED for item in departures)
    assert all(item.stop.id == BOCHUM for item in departures)
    assert BOCHUM in {stop.id for stop in nearby}


async def test_journeys_and_ticket_filter() -> None:
    soon = now_utc() + timedelta(days=2)
    async with TransitClient("vrr") as client:
        direct = await client.journeys("Bochum Hbf", "Dortmund Hbf")
        covered = await client.journeys(BOCHUM, "Köln Hbf", when=soon, deutschlandticket_only=True)
    assert direct
    assert covered
    for journey in covered:
        assert journey.deutschlandticket.status == "eligible"
        assert journey.departure is not None
        assert journey.departure.status is TimeStatus.SCHEDULED, "no live data two days ahead"


async def test_unknown_stop_and_disruptions() -> None:
    async with TransitClient("vrr") as client:
        with pytest.raises(StopNotFoundError):
            await client.departures("de:05911:99999999")
        await client.disruptions(BOCHUM)

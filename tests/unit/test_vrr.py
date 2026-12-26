"""VRR provider against synthetic payloads, through the public client."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests import payloads as p
from tests.conftest import FakeEfa
from transitcore import (
    EventTime,
    GeoPoint,
    Leg,
    Stop,
    StopCall,
    TimeStatus,
    TransitClient,
    TransportMode,
)
from transitcore.errors import (
    AmbiguousStopError,
    InvalidArgumentError,
    InvalidResponseError,
    StopNotFoundError,
)
from transitcore.timeutil import BERLIN

WHEN = datetime(2026, 7, 1, 10, 0, tzinfo=UTC)


# --- Stops -------------------------------------------------------------------


async def test_search_sorts_by_quality_and_ignores_the_noise_message(
    efa: FakeEfa, client: TransitClient
) -> None:
    stops = [
        p.location("de:1:1", "Testhausen, Nord", matchQuality=240),
        p.location("de:1:2", "Testhausen, Hbf", matchQuality=992, productClasses=[1, 13]),
        p.location("poi", "Testhausen, Museum", matchQuality=999, type="poi"),
    ]
    efa.on("STOPFINDER_REQUEST", {**p.message(-8011), "locations": stops})
    found = await client.search_stations("Testhausen")
    assert [stop.name for stop in found] == ["Testhausen Hbf", "Testhausen Nord"]
    assert found[0].modes == {TransportMode.SUBURBAN_RAIL, TransportMode.REGIONAL_RAIL}


async def test_search_without_match_is_empty(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {**p.message(-8020), "locations": []})
    assert await client.search_stations("xqzvwk") == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Hbf", "Köln Hbf"), ("Köln, Hbf", "Köln Hbf"), ("Köln, Köln Hbf", "Köln Hbf")],
)
async def test_stop_names_are_normalised(
    efa: FakeEfa, client: TransitClient, raw: str, expected: str
) -> None:
    stop = p.location(name=raw, parent={"name": "Köln", "type": "locality"})
    efa.on("STOPFINDER_REQUEST", {"locations": [stop]})
    assert (await client.search_stations("Köln"))[0].name == expected


async def test_nearby_sends_lon_lat_and_sorts_by_distance(
    efa: FakeEfa, client: TransitClient
) -> None:
    far = p.location("de:1:1", properties={"distance": 300})
    near = p.location("de:1:2", properties={"distance": 50})
    efa.on("COORD_REQUEST", {"locations": [far, near]})
    found = await client.nearby(51.48, 7.22)
    assert [stop.distance_m for stop in found] == [50, 300]
    assert efa.params()["coord"].startswith("7.22:51.48:")


# --- Resolving names -----------------------------------------------------------


async def test_clear_name_is_resolved(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location(matchQuality=992)]})
    efa.on("DM_REQUEST", {"stopEvents": [p.event()]})
    await client.departures("Testhausen Hbf")
    assert efa.params()["name_dm"] == p.ALPHA


async def test_vague_name_raises_with_candidates(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location(matchQuality=250)]})
    with pytest.raises(AmbiguousStopError, match="Testhausen Hbf") as caught:
        await client.departures("Test")
    assert caught.value.candidates[0].id == p.ALPHA


async def test_exact_name_is_clear_despite_low_score(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location(matchQuality=865)]})
    efa.on("DM_REQUEST", {"stopEvents": []})
    assert await client.departures("testhausen, hbf") == []


async def test_unknown_name_raises(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {**p.message(-8020), "locations": []})
    with pytest.raises(StopNotFoundError):
        await client.departures("xqzvwk")


async def test_stop_id_skips_the_search(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"stopEvents": []})
    await client.departures(p.ALPHA)
    assert len(efa.requests) == 1


# --- Departures and arrivals -----------------------------------------------------


async def test_departure_keeps_plan_and_prediction_apart(
    efa: FakeEfa, client: TransitClient
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event()]})
    (item,) = await client.departures(p.ALPHA)
    assert item.time.planned == WHEN
    assert item.time.delay == timedelta(minutes=5)
    assert (item.stop.id, item.stop.name, item.platform) == (p.ALPHA, "Testhausen Hbf", "7")
    assert (item.line.name, item.line.category, item.direction) == ("RE1", "RE", "Zielstadt")
    assert item.provenance.provider == "vrr"
    assert "VRR" in item.provenance.attribution


async def test_unmonitored_estimate_is_not_live_data(efa: FakeEfa, client: TransitClient) -> None:
    """Regression: EFA copies the plan into the estimate for trips it does not track."""
    planned = "2026-07-01T10:00:00Z"
    efa.on("DM_REQUEST", {"stopEvents": [p.event(planned, planned, monitored=False)]})
    (item,) = await client.departures(p.ALPHA)
    assert item.time.status is TimeStatus.SCHEDULED
    assert item.time.delay is None


@pytest.mark.parametrize("flag", [{"isCancelled": True}, {"realtimeStatus": ["TRIP_CANCELLED"]}])
async def test_cancelled_departure(
    efa: FakeEfa, client: TransitClient, flag: dict[str, Any]
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event() | flag]})
    (item,) = await client.departures(p.ALPHA)
    assert item.time.status is TimeStatus.CANCELLED


async def test_arrivals_show_the_origin(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event(prefix="arrival")]})
    (item,) = await client.arrivals(p.ALPHA)
    assert item.direction == "Startstadt"
    assert efa.params()["itdDateTimeDepArr"] == "arr"


async def test_train_type_is_ignored_for_trams(efa: FakeEfa, client: TransitClient) -> None:
    tram = p.transportation("318", 4, "NRB")
    efa.on("DM_REQUEST", {"stopEvents": [p.event(transportation=tram)]})
    (item,) = await client.departures(p.ALPHA)
    assert (item.line.mode, item.line.category) == (TransportMode.TRAM, None)


async def test_bare_train_number_gets_its_category(efa: FakeEfa, client: TransitClient) -> None:
    train = p.transportation("921", 16, "ICE")
    efa.on("DM_REQUEST", {"stopEvents": [p.event(transportation=train)]})
    assert (await client.departures(p.ALPHA))[0].line.name == "ICE 921"


async def test_unknown_stop_does_not_return_lookalikes(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"systemMessages": [], "locations": [p.location("de:9:9")]})
    with pytest.raises(StopNotFoundError):
        await client.departures("de:05911:99999999")


async def test_known_stop_without_service_is_empty(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"systemMessages": [], "locations": [p.location(p.ALPHA)]})
    assert await client.departures(p.ALPHA) == []


async def test_one_broken_record_does_not_hide_the_rest(
    efa: FakeEfa, client: TransitClient
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [{"location": {}}, p.event()]})
    assert len(await client.departures(p.ALPHA)) == 1


async def test_only_broken_records_raise(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [{"location": {}}]})
    with pytest.raises(InvalidResponseError):
        await client.departures(p.ALPHA)


async def test_request_uses_german_wall_clock(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"stopEvents": []})
    await client.departures(p.ALPHA, when=datetime(2026, 7, 1, 22, 30, tzinfo=UTC))
    assert (efa.params()["itdDate"], efa.params()["itdTime"]) == ("20260702", "0030")


async def test_second_autumn_hour_drops_results_from_the_first(
    efa: FakeEfa, client: TransitClient
) -> None:
    """02:30 happens twice on 25 October. EFA cannot tell which one we mean."""
    first, second = "2026-10-25T00:35:00Z", "2026-10-25T01:35:00Z"
    efa.on("DM_REQUEST", {"stopEvents": [p.event(first, None), p.event(second, None)]})
    when = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN, fold=1)
    (item,) = await client.departures(p.ALPHA, when=when)
    assert item.time.planned == datetime(2026, 10, 25, 1, 35, tzinfo=UTC)


async def test_late_train_from_before_the_requested_time_is_kept(
    efa: FakeEfa, client: TransitClient
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event("2026-07-01T09:50:00Z", "2026-07-01T10:10:00Z")]})
    assert len(await client.departures(p.ALPHA, when=WHEN)) == 1


# --- Journeys --------------------------------------------------------------------


async def test_journey_with_walk_and_intermediate_stop(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(), p.walk()]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    train, walk = journey.legs
    assert [call.stop.name for call in train.intermediate_stops] == ["Testhausen Mitte"]
    assert walk.is_walk
    assert walk.distance_m == 603
    assert (journey.transfers, journey.duration) == (0, timedelta(minutes=40))
    assert not journey.cancelled


async def test_untracked_journey_has_no_delay(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(monitored=False)]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert journey.departure is not None
    assert journey.departure.status is TimeStatus.SCHEDULED


async def test_delay_reveals_missed_connection(efa: FakeEfa, client: TransitClient) -> None:
    late = p.leg(arrival_live="2026-07-01T10:45:00Z")
    onward = p.leg("2026-07-01T10:35:00Z", "2026-07-01T11:00:00Z")
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [late, onward]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert journey.transfers == 1
    assert journey.has_missed_connection


async def test_cancelled_leg_cancels_the_journey(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(isCancelled=True)]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert journey.cancelled


async def test_departed_journey_is_dropped_and_the_limit_filled(
    efa: FakeEfa, client: TransitClient
) -> None:
    """Regression: EFA returns three journeys at most and may include one already gone."""

    def at(hour: int, minute: int) -> dict[str, Any]:
        start = f"2026-07-01T{hour:02}:{minute:02}:00Z"
        return {"legs": [p.leg(start, "2026-07-01T14:00:00Z")]}

    efa.on(
        "TRIP_REQUEST2",
        {"journeys": [at(9, 55), at(10, 10), at(10, 40)]},
        {"journeys": [at(10, 40), at(11, 10)]},
    )
    found = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=3)
    times = [f"{j.departure.planned:%H:%M}" for j in found if j.departure]
    assert times == ["10:10", "10:40", "11:10"]
    assert efa.params()["itdTime"] == "1241"


async def test_paging_stops_when_nothing_new_appears(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg()]}]})
    assert len(await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=3)) == 1
    assert len(efa.requests) == 2


async def test_arrive_by_drops_late_arrivals(efa: FakeEfa, client: TransitClient) -> None:
    early = {"legs": [p.leg(arrival="2026-07-01T09:59:00Z", departure="2026-07-01T09:30:00Z")]}
    late = {"legs": [p.leg(arrival="2026-07-01T10:20:00Z")]}
    efa.on("TRIP_REQUEST2", {"journeys": [early, late]})
    assert len(await client.journeys(p.ALPHA, p.BETA, when=WHEN, arrive_by=True)) == 1
    assert efa.params()["itdTripDateTimeDepArr"] == "arr"


async def test_deutschlandticket_only_excludes_long_distance(
    efa: FakeEfa, client: TransitClient
) -> None:
    ice = p.leg(line=p.transportation("ICE 1", 16, "ICE"))
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [ice]}, {"legs": [p.leg()]}]})
    found = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=2, deutschlandticket_only=True)
    assert efa.params()["exclMOT_16"] == "1"
    assert [journey.deutschlandticket.status for journey in found] == ["eligible"]


async def test_coordinates_can_be_endpoints(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": []})
    assert await client.journeys(p.ALPHA, GeoPoint(lat=51.5, lon=7.4), when=WHEN) == []
    assert efa.params()["type_destination"] == "coord"


async def test_unknown_destination_raises_despite_http_200(
    efa: FakeEfa, client: TransitClient
) -> None:
    efa.on("TRIP_REQUEST2", p.message(-8011, "destination: multiple matches"))
    with pytest.raises(StopNotFoundError):
        await client.journeys(p.ALPHA, "de:00000:1")


@pytest.mark.parametrize("body", [p.message(-1234, "boom"), {}, []])
async def test_unexplained_answer_is_an_error_not_an_empty_result(
    efa: FakeEfa, client: TransitClient, body: Any
) -> None:
    efa.on("TRIP_REQUEST2", httpx.Response(200, json=body))
    with pytest.raises(InvalidResponseError):
        await client.journeys(p.ALPHA, p.BETA)


# --- Disruptions and argument checks -------------------------------------------------


async def test_disruption_text_is_plain(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("ADDINFO_REQUEST", {"infos": {"current": [p.disruption()], "affected": {}}})
    (item,) = await client.disruptions(p.ALPHA)
    assert (item.title, item.text) == ("Aufzug", "Defekt & gesperrt")
    assert item.periods[0].end is None


async def test_no_disruptions(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("ADDINFO_REQUEST", {"infos": None})
    assert await client.disruptions(p.ALPHA) == []


async def test_bad_arguments_fail_before_any_request(efa: FakeEfa, client: TransitClient) -> None:
    with pytest.raises(ValueError, match="time zone"):
        await client.departures(p.ALPHA, when=datetime(2026, 7, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="at least 1"):
        await client.departures(p.ALPHA, limit=0)
    with pytest.raises(ValueError, match="arrive_by"):
        await client.journeys(p.ALPHA, p.BETA, arrive_by=True)
    with pytest.raises(ValueError, match="empty"):
        await client.search_stations("  ")
    assert efa.requests == []


# --- What exactly is sent to VRR ---------------------------------------------------


async def test_board_request(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("DM_REQUEST", {"stopEvents": []})
    await client.departures(p.ALPHA, limit=7)
    sent = efa.params()
    assert (sent["name_dm"], sent["limit"], sent["useRealtime"]) == (p.ALPHA, "7", "1")
    assert (sent["mode"], sent["itdDateTimeDepArr"]) == ("direct", "dep")
    assert "itdDate" not in sent


async def test_journey_request(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": []})
    await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=2)
    sent = efa.params()
    assert (sent["name_origin"], sent["name_destination"]) == (p.ALPHA, p.BETA)
    assert (sent["calcNumberOfTrips"], sent["useRealtime"]) == ("2", "1")
    assert not any(name.startswith("exclMOT") for name in sent)
    await client.journeys(p.ALPHA, p.BETA, when=WHEN, deutschlandticket_only=True)
    assert {"exclMOT_14", "exclMOT_15", "exclMOT_16", "excludedMeans"} <= set(efa.params())


async def test_nearby_and_disruption_requests(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("COORD_REQUEST", {"locations": [p.location(coord=[51.5, 7.2])]})
    (stop,) = await client.nearby(51.48, 7.22, radius_m=750, limit=4)
    assert (efa.params()["radius_1"], efa.params()["max"]) == ("750", "4")
    assert stop.location == GeoPoint(lat=51.5, lon=7.2)
    efa.on("ADDINFO_REQUEST", {"infos": {"current": []}})
    await client.disruptions(p.ALPHA)
    assert efa.params()["itdLPxx_selStop"] == p.ALPHA


# --- Regressions found by an independent review ---------------------------------------


@pytest.mark.parametrize("late", [1, 30, 45])
async def test_walk_starts_when_the_late_train_arrives(
    efa: FakeEfa, client: TransitClient, late: int
) -> None:
    """Footpaths carry no live flag, so they used to start before a late train arrived."""

    def live(minute: int) -> str:
        return (WHEN + timedelta(minutes=minute + late)).isoformat()

    train = p.leg(departure_live=live(0), arrival_live=live(30))
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [train, p.walk()]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert not journey.has_missed_connection
    assert journey.duration == timedelta(minutes=40)
    assert journey.arrival is not None
    assert journey.arrival.delay == timedelta(minutes=late)


@pytest.mark.parametrize(("late", "missed"), [(1, False), (20, False), (21, True)])
async def test_change_with_a_walk_uses_the_spare_time(
    efa: FakeEfa, client: TransitClient, late: int, missed: bool
) -> None:
    """Arrive 10:30, walk 10 minutes, leave 11:00: twenty minutes to spare."""
    train = p.leg(arrival_live=(WHEN + timedelta(minutes=30 + late)).isoformat())
    onward = p.leg("2026-07-01T11:00:00Z", "2026-07-01T11:30:00Z")
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [train, p.walk(), onward]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert journey.has_missed_connection is missed


@pytest.mark.parametrize("body", [p.message(-4001, "invalid date"), {}, []])
async def test_failure_is_never_reported_as_nothing(
    efa: FakeEfa, client: TransitClient, body: Any
) -> None:
    """Observed live: an invalid date answers HTTP 200, an error and the known stop."""
    if isinstance(body, dict) and body:
        body = {**body, "locations": [p.location(p.ALPHA)]}
    for endpoint in ("DM_REQUEST", "ADDINFO_REQUEST"):
        efa.on(endpoint, httpx.Response(200, json=body))
    with pytest.raises(InvalidResponseError):
        await client.departures(p.ALPHA)
    with pytest.raises(InvalidResponseError):
        await client.disruptions(p.ALPHA)
    efa.on("STOPFINDER_REQUEST", {**p.message(-1234, "busy"), "locations": []})
    with pytest.raises(InvalidResponseError):
        await client.search_stations("Test")


async def test_search_recovers_after_an_error(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", p.message(-1234, "busy"), {"locations": [p.location()]})
    with pytest.raises(InvalidResponseError):
        await client.search_stations("Test")
    assert len(await client.search_stations("Test")) == 1


async def test_broken_message_does_not_hide_the_train(efa: FakeEfa, client: TransitClient) -> None:
    broken = {"type": "infrastructure"}
    efa.on("DM_REQUEST", {"stopEvents": [p.event(infos=[broken, p.disruption()])]})
    (item,) = await client.departures(p.ALPHA)
    assert [message.title for message in item.disruptions] == ["Aufzug"]
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(infos=[p.disruption()])]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert len(journey.legs[0].disruptions) == 1


async def test_changed_platform_is_shown(efa: FakeEfa, client: TransitClient) -> None:
    place = p.platform()
    place["properties"]["platformName"] = "9"
    efa.on("DM_REQUEST", {"stopEvents": [p.event(location=place)]})
    (item,) = await client.departures(p.ALPHA)
    assert (item.planned_platform, item.platform) == ("7", "9")


async def test_unidentified_vehicle_is_not_a_walk(efa: FakeEfa, client: TransitClient) -> None:
    unknown = p.transportation()
    del unknown["product"]
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(line=unknown)]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert not journey.legs[0].is_walk
    assert journey.deutschlandticket.status == "unknown"


async def test_ticket_filter_keeps_looking(efa: FakeEfa, client: TransitClient) -> None:
    def at(minute: int, category: str | None) -> dict[str, Any]:
        line = p.transportation("X", 13, category)
        return {"legs": [p.leg(f"2026-07-01T10:{minute}:00Z", "2026-07-01T11:30:00Z", line=line)]}

    efa.on(
        "TRIP_REQUEST2",
        {"journeys": [at(10, None), at(20, None), at(30, None)]},
        {"journeys": [at(40, "RE")]},
    )
    found = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1, deutschlandticket_only=True)
    assert [f"{j.departure.planned:%H:%M}" for j in found if j.departure] == ["10:40"]


async def test_arrive_by_respects_live_delays_and_looks_further_back(
    efa: FakeEfa, client: TransitClient
) -> None:
    def arriving(start: str, planned: str, live: str) -> dict[str, Any]:
        leg = p.leg(
            f"2026-07-01T{start}:00Z",
            f"2026-07-01T{planned}:00Z",
            arrival_live=f"2026-07-01T{live}Z",
        )
        return {"legs": [leg]}

    efa.on(
        "TRIP_REQUEST2",
        {"journeys": [arriving("09:00", "09:55", "10:40:00")]},
        {"journeys": [arriving("08:30", "09:25", "09:25:00")]},
    )
    found = await client.journeys(p.ALPHA, p.BETA, when=WHEN, arrive_by=True, limit=1)
    assert [j.arrival.expected.minute for j in found if j.arrival] == [25]
    assert efa.params()["itdTime"] == "1154"


async def test_two_equally_good_names_are_ambiguous(efa: FakeEfa, client: TransitClient) -> None:
    def town_hall(stop_id: str, town: str, score: int) -> dict[str, Any]:
        parent = {"name": town, "type": "locality"}
        return p.location(stop_id, "Rathaus", parent=parent, matchQuality=score)

    essen, bochum = town_hall("de:1:1", "Essen", 950), town_hall("de:1:2", "Bochum", 950)
    efa.on("STOPFINDER_REQUEST", {"locations": [essen, bochum]})
    with pytest.raises(AmbiguousStopError):
        await client.departures("Rathaus")


async def test_busy_stop_in_the_repeated_hour_is_not_reported_as_empty(
    efa: FakeEfa, client: TransitClient
) -> None:
    first_hour = [p.event(f"2026-10-25T00:{minute}:00Z", None) for minute in range(30, 60)]
    efa.on("DM_REQUEST", {"stopEvents": first_hour})
    when = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN, fold=1)
    with pytest.raises(InvalidResponseError, match="03:00"):
        await client.departures(p.ALPHA, when=when, limit=5)
    assert efa.params()["limit"] == "40"


async def test_impossible_questions_are_rejected(efa: FakeEfa, client: TransitClient) -> None:
    with pytest.raises(InvalidArgumentError, match="9999"):
        await client.departures(p.ALPHA, when=datetime.max.replace(tzinfo=UTC))
    with pytest.raises(InvalidArgumentError, match="Earth"):
        await client.nearby(100, 7)
    assert efa.requests == []


# --- Details that a change could break silently ----------------------------------------


@pytest.mark.parametrize(
    ("product_class", "mode"),
    [
        (0, "regional_rail"), (1, "suburban_rail"), (2, "subway"), (4, "tram"), (5, "bus"),
        (8, "cable"), (9, "ferry"), (10, "on_demand"), (11, "other"), (12, "flight"),
        (13, "regional_rail"), (16, "long_distance_rail"), (17, "rail_replacement"),
        (19, "community_bus"), (77, "other"),
    ],
)  # fmt: skip
async def test_product_classes(
    efa: FakeEfa, client: TransitClient, product_class: int, mode: str
) -> None:
    line = p.transportation("X", product_class, None)
    efa.on("DM_REQUEST", {"stopEvents": [p.event(transportation=line)]})
    assert (await client.departures(p.ALPHA))[0].line.mode == mode


@pytest.mark.parametrize("product_class", [99, 100])
async def test_footpath_classes(efa: FakeEfa, client: TransitClient, product_class: int) -> None:
    path = p.leg(line={"product": {"class": product_class}})
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [path]}]})
    assert (await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1))[0].legs[0].is_walk


@pytest.mark.parametrize(
    "flag", [{"isRealtimeControlled": True}, {"realtimeStatus": ["MONITORED"]}]
)
async def test_either_live_flag_counts(
    efa: FakeEfa, client: TransitClient, flag: dict[str, Any]
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event(monitored=False) | flag]})
    assert (await client.departures(p.ALPHA))[0].time.status is TimeStatus.PREDICTED


async def test_limits_hold_even_if_the_server_sends_more(
    efa: FakeEfa, client: TransitClient
) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event()] * 5})
    assert len(await client.departures(p.ALPHA, limit=2)) == 2
    assert len(await client.departures(p.ALPHA, limit=2, when=WHEN)) == 2
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location()] * 5})
    assert len(await client.search_stations("Test", limit=2)) == 2


async def test_scores_below_900_need_a_question(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location(matchQuality=899)]})
    with pytest.raises(AmbiguousStopError):
        await client.departures("Testhausen Bahnhof")


async def test_delay_on_the_way_changes_the_duration(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg(arrival_live="2026-07-01T10:45:00Z")]}]})
    (journey,) = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=1)
    assert journey.duration == timedelta(minutes=45)


async def test_message_period_starts_when_stated(efa: FakeEfa, client: TransitClient) -> None:
    efa.on("ADDINFO_REQUEST", {"infos": {"current": [p.disruption()]}})
    (item,) = await client.disruptions(p.ALPHA)
    assert item.periods[0].start == datetime(2026, 7, 1, tzinfo=UTC)


async def test_asks_three_times_at_most(efa: FakeEfa, client: TransitClient) -> None:
    def leaving(minute: int) -> dict[str, Any]:
        return {"journeys": [{"legs": [p.leg(f"2026-07-01T10:{minute}:00Z")]}]}

    efa.on("TRIP_REQUEST2", leaving(10), leaving(12), leaving(14), leaving(16))
    found = await client.journeys(p.ALPHA, p.BETA, when=WHEN, limit=6)
    assert len(found) == 3


@pytest.mark.parametrize("end", ["departure", "arrival"])
def test_a_leg_is_cancelled_if_either_end_is(end: str) -> None:
    stop = Stop(id="de:1:1", name="Test", provider="test")
    normal, cancelled = EventTime(planned=WHEN), EventTime(planned=WHEN, cancelled=True)
    leg = Leg(
        line=None,
        origin=StopCall(stop=stop, departure=cancelled if end == "departure" else normal),
        destination=StopCall(stop=stop, arrival=cancelled if end == "arrival" else normal),
        duration=timedelta(minutes=5),
    )
    assert leg.cancelled

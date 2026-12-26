"""REST API and command line, both on top of the fake VRR server."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests import payloads as p
from tests.conftest import FakeEfa
from transitcore import TransitClient
from transitcore.api import create_app
from transitcore.cli import main
from transitcore.http import HttpFetcher, RateLimiter
from transitcore.providers import VrrProvider


def make_client(efa: FakeEfa) -> TransitClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(efa))
    fetcher = HttpFetcher(http, RateLimiter(1000, 1000), max_attempts=1)
    return TransitClient(VrrProvider(fetcher, "https://efa.test/"))


@pytest.fixture
def api(efa: FakeEfa) -> Iterator[TestClient]:
    with TestClient(create_app(make_client(efa))) as client:
        yield client


def test_health_and_provider(api: TestClient) -> None:
    assert api.get("/health").json() == {"status": "ok"}
    assert "journeys" in api.get("/v1/provider").json()["capabilities"]


def test_departures_expose_status_and_source(api: TestClient, efa: FakeEfa) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event(), p.event(monitored=False)]})
    live, planned = api.get("/v1/departures", params={"stop": p.ALPHA}).json()
    assert (live["time"]["status"], live["time"]["delay"]) == ("predicted", "PT5M")
    assert (planned["time"]["status"], planned["time"]["delay"]) == ("scheduled", None)
    assert live["provenance"]["attribution"]


@pytest.mark.parametrize(
    ("path", "endpoint", "body", "params"),
    [
        ("stops", "STOPFINDER_REQUEST", {"locations": [p.location()]}, {"query": "Test"}),
        ("stops/nearby", "COORD_REQUEST", {"locations": [p.location()]}, {"lat": 51, "lon": 7}),
        ("arrivals", "DM_REQUEST", {"stopEvents": [p.event(prefix="arrival")]}, {"stop": p.ALPHA}),
        (
            "disruptions",
            "ADDINFO_REQUEST",
            {"infos": {"current": [p.disruption()]}},
            {"stop": p.ALPHA},
        ),
        (
            "journeys",
            "TRIP_REQUEST2",
            {"journeys": [{"legs": [p.leg()]}]},
            {"origin": p.ALPHA, "destination": p.BETA, "when": "2026-07-01T10:00:00Z"},
        ),
    ],
)
def test_every_endpoint_answers(
    api: TestClient, efa: FakeEfa, path: str, endpoint: str, body: Any, params: dict[str, Any]
) -> None:
    efa.on(endpoint, body)
    response = api.get(f"/v1/{path}", params=params)
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_ambiguous_stop_is_409_with_candidates(api: TestClient, efa: FakeEfa) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location(matchQuality=250)]})
    response = api.get("/v1/departures", params={"stop": "Test"})
    assert response.status_code == 409
    assert response.json()["candidates"][0]["id"] == p.ALPHA


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx.Response(500), 503),
        (httpx.Response(429, headers={"Retry-After": "120"}), 503),
        (httpx.Response(200, text="<html>"), 502),
        ({"locations": []}, 404),
    ],
)
def test_provider_problems_map_to_status_codes(
    api: TestClient, efa: FakeEfa, answer: Any, status: int
) -> None:
    efa.on("DM_REQUEST", answer)
    response = api.get("/v1/departures", params={"stop": p.ALPHA})
    assert response.status_code == status
    if isinstance(answer, httpx.Response) and answer.status_code == 429:
        assert response.headers["Retry-After"] == "120"


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 41}, {"when": "2026-07-01T10:00:00"}])
def test_invalid_parameters_are_422(api: TestClient, efa: FakeEfa, params: dict[str, Any]) -> None:
    assert api.get("/v1/departures", params={"stop": p.ALPHA, **params}).status_code == 422
    assert efa.requests == []


def test_openapi_lists_all_paths(api: TestClient) -> None:
    paths = api.get("/openapi.json").json()["paths"]
    assert {"/v1/stops", "/v1/departures", "/v1/journeys", "/v1/disruptions"} <= set(paths)


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["search", "Test"], "Testhausen Hbf"),
        (["departures", p.ALPHA, "--when", "2026-07-01T12:00"], "12:00 +5"),
        (["arrivals", p.ALPHA], "Startstadt"),
        (["disruptions", p.ALPHA], "Defekt & gesperrt"),
        (["journeys", p.ALPHA, p.BETA, "--when", "2026-07-01T12:00", "--dticket"], "eligible"),
    ],
)
def test_cli_commands(
    efa: FakeEfa, capsys: pytest.CaptureFixture[str], argv: list[str], expected: str
) -> None:
    efa.on("STOPFINDER_REQUEST", {"locations": [p.location()]})
    prefix = "arrival" if argv[0] == "arrivals" else "departure"
    efa.on("DM_REQUEST", {"stopEvents": [p.event(prefix=prefix)]})
    efa.on("ADDINFO_REQUEST", {"infos": {"current": [p.disruption()]}})
    efa.on("TRIP_REQUEST2", {"journeys": [{"legs": [p.leg()]}]})
    assert main(argv, make_client(efa)) == 0
    assert expected in capsys.readouterr().out


def test_cli_marks_timetable_and_cancelled(
    efa: FakeEfa, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [p.event(monitored=False), p.event(isCancelled=True)]
    efa.on("DM_REQUEST", {"stopEvents": events})
    main(["departures", p.ALPHA], make_client(efa))
    output = capsys.readouterr().out
    assert "(timetable)" in output
    assert "cancelled" in output


def test_cli_json_and_empty_and_error(efa: FakeEfa, capsys: pytest.CaptureFixture[str]) -> None:
    efa.on("DM_REQUEST", {"stopEvents": [p.event()]})
    assert main(["--json", "departures", p.ALPHA], make_client(efa)) == 0
    assert json.loads(capsys.readouterr().out)[0]["line"]["name"] == "RE1"
    efa.on("DM_REQUEST", {"stopEvents": []})
    assert main(["departures", p.ALPHA], make_client(efa)) == 0
    assert "Nothing found" in capsys.readouterr().out
    efa.on("DM_REQUEST", {"locations": []})
    assert main(["departures", p.ALPHA], make_client(efa)) == 1
    assert "does not know" in capsys.readouterr().err

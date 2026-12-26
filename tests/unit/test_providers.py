from __future__ import annotations

import json
import logging

import pytest

from transitcore import Capability, Provider, Settings, Stop, TransitClient
from transitcore.client import _user_agent
from transitcore.errors import ConfigurationError, UnsupportedCapabilityError
from transitcore.log import JsonFormatter, log_event
from transitcore.models import GeoPoint
from transitcore.providers import VrrProvider

METHODS = {
    Capability.STOP_SEARCH: "search_stops",
    Capability.NEARBY: "nearby_stops",
    Capability.STOP_EVENTS: "stop_events",
    Capability.JOURNEYS: "journeys",
    Capability.DISRUPTIONS: "disruptions",
}


class SearchOnly(Provider):
    name = "search-only"
    capabilities = frozenset({Capability.STOP_SEARCH})

    async def search_stops(self, query: str, *, limit: int) -> list[Stop]:
        return [Stop(id="1", name=query, provider=self.name)]


@pytest.mark.parametrize("provider", [VrrProvider, SearchOnly])
def test_declared_capabilities_match_the_code(provider: type[Provider]) -> None:
    implemented = {
        capability
        for capability, method in METHODS.items()
        if getattr(provider, method) is not getattr(Provider, method)
    }
    assert implemented == provider.capabilities


async def test_missing_capability_raises() -> None:
    async with TransitClient(SearchOnly()) as client:
        assert client.capabilities == {Capability.STOP_SEARCH}
        with pytest.raises(UnsupportedCapabilityError, match="journeys"):
            await client.journeys("a", "b")
        with pytest.raises(UnsupportedCapabilityError, match="nearby"):
            await client.nearby(51, 7)
        with pytest.raises(UnsupportedCapabilityError, match="stop_events"):
            await client.departures("a")
        with pytest.raises(UnsupportedCapabilityError, match="disruptions"):
            await client.disruptions("a")
        with pytest.raises(UnsupportedCapabilityError):
            await client.journeys(GeoPoint(lat=51, lon=7), "b")


async def test_stop_from_another_provider_is_refused() -> None:
    async with TransitClient(SearchOnly()) as client:
        with pytest.raises(ValueError, match="belongs to provider 'vrr'"):
            await client.departures(Stop(id="1", name="A", provider="vrr"))


def test_unknown_provider_name() -> None:
    with pytest.raises(ConfigurationError, match="hafas"):
        TransitClient("hafas")


async def test_named_provider_opens_and_closes() -> None:
    async with TransitClient("vrr", settings=Settings()) as client:
        assert client.provider_name == "vrr"


def test_contact_is_sent_only_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "(" not in _user_agent("")
    monkeypatch.setenv("TRANSITCORE_CONTACT", "https://example.org")
    assert _user_agent(Settings().contact).endswith("(+https://example.org)")


def test_json_log_contains_structured_fields(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="transitcore"):
        log_event(logging.INFO, "http_retry", attempt=2)
    entry = json.loads(JsonFormatter().format(caplog.records[0]))
    assert (entry["event"], entry["attempt"], entry["level"]) == ("http_retry", 2, "info")

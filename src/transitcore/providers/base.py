"""The contract every provider implements."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import ClassVar

from transitcore.errors import UnsupportedCapabilityError
from transitcore.models import Disruption, GeoPoint, Journey, Stop, StopEvent, StopEventKind


class Capability(StrEnum):
    STOP_SEARCH = "stop_search"
    NEARBY = "nearby"
    STOP_EVENTS = "stop_events"
    JOURNEYS = "journeys"
    DISRUPTIONS = "disruptions"


class Provider:
    """Base class for providers.

    Subclasses list what they can do in ``capabilities`` and override exactly the
    matching methods. Everything else raises ``UnsupportedCapabilityError``.
    """

    name: ClassVar[str]
    capabilities: ClassVar[frozenset[Capability]] = frozenset()

    async def search_stops(self, query: str, *, limit: int) -> list[Stop]:
        raise self._unsupported(Capability.STOP_SEARCH)

    async def nearby_stops(self, point: GeoPoint, *, radius_m: int, limit: int) -> list[Stop]:
        raise self._unsupported(Capability.NEARBY)

    async def stop_events(
        self, stop_id: str, *, kind: StopEventKind, when: datetime | None, limit: int
    ) -> list[StopEvent]:
        raise self._unsupported(Capability.STOP_EVENTS)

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
        """Soonest first. With ``deutschlandticket_only`` every journey must be clearly covered."""
        raise self._unsupported(Capability.JOURNEYS)

    async def disruptions(self, stop_id: str) -> list[Disruption]:
        raise self._unsupported(Capability.DISRUPTIONS)

    def is_stop_id(self, text: str) -> bool:
        """Whether ``text`` is a stop ID of this provider rather than a name."""
        return False

    def is_clear_match(self, matches: list[Stop], query: str) -> bool:
        """Whether the first search result can be used without asking the user."""
        same = [stop for stop in matches if _letters(stop.name) == _letters(query)]
        return len(same) == 1 and same[0] == matches[0]

    def _unsupported(self, capability: Capability) -> UnsupportedCapabilityError:
        return UnsupportedCapabilityError(f"Provider {self.name!r} does not support {capability}")


def _letters(text: str) -> str:
    """Letters and digits only, so "Winterberg, Bahnhof" equals "winterberg bahnhof"."""
    return "".join(char for char in text.casefold() if char.isalnum())

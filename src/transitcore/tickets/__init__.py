"""Deutschlandticket eligibility.

Providers do not report eligibility, so it is derived from general rules. When a rule
does not clearly apply, the verdict is ``UNKNOWN``. It is guidance, not a guarantee.
"""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from datetime import date
from functools import cache
from importlib.resources import files

from pydantic import BaseModel, TypeAdapter

from transitcore.models import Leg, TicketStatus, TicketVerdict, TransportMode
from transitcore.timeutil import to_berlin

_COVERED_MODES = frozenset(
    {
        TransportMode.REGIONAL_RAIL,
        TransportMode.SUBURBAN_RAIL,
        TransportMode.SUBWAY,
        TransportMode.TRAM,
        TransportMode.BUS,
    }
)
_LONG_DISTANCE_CATEGORIES = frozenset(
    [
        "ICE",
        "IC",
        "EC",
        "ECE",
        "EN",
        "NJ",
        "RJ",
        "RJX",
        "TGV",
        "EST",
        "ES",
        "FLX",
        "FLIXTRAIN",
        "WB",
        "D",
    ]
)


class _ReportedException(BaseModel):
    categories: frozenset[str]
    towns: tuple[str, ...]
    valid_from: date = date.min
    valid_to: date = date.max


@cache
def _reported_exceptions() -> list[_ReportedException]:
    text = files(__package__).joinpath("reported_exceptions.toml").read_text(encoding="utf-8")
    return TypeAdapter(list[_ReportedException]).validate_python(tomllib.loads(text)["exception"])


def judge_leg(leg: Leg) -> TicketVerdict:
    """Decide whether the Deutschlandticket covers one leg in second class."""
    if leg.line is None:
        return _verdict(TicketStatus.ELIGIBLE, "Walking")
    line, category = leg.line, (leg.line.category or "").upper()

    if (
        line.mode is TransportMode.LONG_DISTANCE_RAIL
        or category in _LONG_DISTANCE_CATEGORIES
        or (line.operator is not None and "flix" in line.operator.name.casefold())
    ):
        if _has_reported_exception(leg, category):
            return _verdict(
                TicketStatus.UNKNOWN,
                f"{line.name}: long-distance train with a reported but unconfirmed exception",
            )
        return _verdict(TicketStatus.NOT_ELIGIBLE, f"{line.name} is a long-distance train")
    if line.mode is TransportMode.FLIGHT:
        return _verdict(TicketStatus.NOT_ELIGIBLE, f"{line.name} is a flight")
    if line.mode not in _COVERED_MODES:
        return _verdict(TicketStatus.UNKNOWN, f"{line.name}: no general rule for {line.mode}")
    if line.mode is TransportMode.REGIONAL_RAIL and not category:
        return _verdict(TicketStatus.UNKNOWN, f"{line.name}: the train category is missing")
    if not all(call.stop.id.startswith("de:") for call in (leg.origin, leg.destination)):
        return _verdict(TicketStatus.UNKNOWN, f"{line.name} may leave Germany")
    return _verdict(TicketStatus.ELIGIBLE, f"{line.name} is regional or local transport")


def judge_journey(legs: Sequence[Leg]) -> TicketVerdict:
    """A journey is only as eligible as its worst leg."""
    verdicts = [judge_leg(leg) for leg in legs]
    for status in (TicketStatus.NOT_ELIGIBLE, TicketStatus.UNKNOWN):
        reasons = [verdict.reason for verdict in verdicts if verdict.status is status]
        if reasons:
            return _verdict(status, "; ".join(reasons))
    return _verdict(TicketStatus.ELIGIBLE, "Every leg is regional or local transport")


def _has_reported_exception(leg: Leg, category: str) -> bool:
    if leg.origin.departure is None:
        return False
    day = to_berlin(leg.origin.departure.planned).date()
    ends = (leg.origin.stop.name, leg.destination.stop.name)
    return any(
        category in rule.categories
        and rule.valid_from <= day <= rule.valid_to
        and all(end.startswith(rule.towns) for end in ends)
        for rule in _reported_exceptions()
    )


def _verdict(status: TicketStatus, reason: str) -> TicketVerdict:
    return TicketVerdict(status=status, reason=reason)

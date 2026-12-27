"""Deutschlandticket eligibility.

Providers do not report eligibility, so it is derived from the official tariff (see
``tariff.toml`` and ``docs/tickets.md``). When no rule clearly applies, the verdict is
``UNKNOWN``. It is guidance for second class, not a guarantee.
"""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from datetime import date
from functools import cache
from importlib.resources import files

from pydantic import BaseModel

from transitcore.models import Leg, Line, TicketStatus, TicketVerdict, TransportMode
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


class _Source(BaseModel):
    title: str
    url: str
    sha256: str
    checked: date
    valid_from: date
    review_by: date


class _Section(BaseModel):
    """A section on which some long-distance trains are covered."""

    name: str
    stops: tuple[str, ...]
    unclear: tuple[str, ...] = ()


class _Tariff(BaseModel):
    source: _Source
    section: tuple[_Section, ...]


@cache
def _tariff() -> _Tariff:
    text = files(__package__).joinpath("tariff.toml").read_text(encoding="utf-8")
    return _Tariff.model_validate(tomllib.loads(text))


def judge_leg(leg: Leg) -> TicketVerdict:
    """Decide whether the Deutschlandticket covers one leg in second class."""
    if leg.line is None:
        return _verdict(TicketStatus.ELIGIBLE, "Walking")
    line, category = leg.line, (leg.line.category or "").upper()

    if (
        line.mode is TransportMode.LONG_DISTANCE_RAIL
        or category in _LONG_DISTANCE_CATEGORIES
        or _is_long_distance_company(line)
    ):
        return _judge_long_distance(leg, line, category)
    if line.mode is TransportMode.FLIGHT:
        return _verdict(TicketStatus.NOT_ELIGIBLE, f"{line.name} is a flight")
    if line.mode is TransportMode.ON_DEMAND:
        return _verdict(TicketStatus.UNKNOWN, f"{line.name}: a surcharge may apply")
    if line.mode not in _COVERED_MODES:
        return _verdict(TicketStatus.UNKNOWN, f"{line.name}: no general rule for {line.mode}")
    if line.mode is TransportMode.REGIONAL_RAIL and not category:
        return _verdict(TicketStatus.UNKNOWN, f"{line.name}: the train category is missing")
    if not all(call.stop.id.startswith("de:") for call in (leg.origin, leg.destination)):
        return _verdict(
            TicketStatus.UNKNOWN,
            f"{line.name} leaves Germany, where only some sections are covered",
        )
    return _verdict(TicketStatus.ELIGIBLE, f"{line.name} is regional or local transport")


def judge_journey(legs: Sequence[Leg]) -> TicketVerdict:
    """A journey is only as eligible as its worst leg."""
    verdicts = [judge_leg(leg) for leg in legs]
    for status in (TicketStatus.NOT_ELIGIBLE, TicketStatus.UNKNOWN):
        reasons = [verdict.reason for verdict in verdicts if verdict.status is status]
        if reasons:
            return _verdict(status, "; ".join(reasons))
    return _verdict(TicketStatus.ELIGIBLE, "Every leg is regional or local transport")


def _company(line: Line) -> str:
    return line.operator.name.casefold() if line.operator else ""


def _is_long_distance_company(line: Line) -> bool:
    """DB Fernverkehr and Flix can also run trains under regional names such as "RE"."""
    return any(name in _company(line) for name in ("db fernverkehr", "flix"))


def _judge_long_distance(leg: Leg, line: Line, category: str) -> TicketVerdict:
    """Not covered, except for some trains of DB Fernverkehr on the sections in the tariff."""
    not_covered = _verdict(TicketStatus.NOT_ELIGIBLE, f"{line.name} is a long-distance train")
    if "flix" in _company(line) or category in _LONG_DISTANCE_CATEGORIES - {"IC", "ICE"}:
        return not_covered
    ends = (leg.origin.stop.name, leg.destination.stop.name)
    for section in _tariff().section:
        if not all(_is_at(end, section.stops + section.unclear) for end in ends):
            continue
        certain = all(_is_at(end, section.stops) for end in ends)
        if not certain or category in ("", "ICE"):
            reason = f"{line.name}: the tariff is unclear about this train on {section.name}"
            return _verdict(TicketStatus.UNKNOWN, reason)
        if not _was_checked_for(leg):
            reason = f"{line.name}: released on {section.name}, but not checked for this date"
            return _verdict(TicketStatus.UNKNOWN, reason)
        return _verdict(TicketStatus.ELIGIBLE, f"{line.name} is released on {section.name}")
    return not_covered


def _was_checked_for(leg: Leg) -> bool:
    if leg.origin.departure is None:
        return False
    source = _tariff().source
    return source.valid_from <= to_berlin(leg.origin.departure.planned).date() <= source.review_by


def _is_at(stop: str, places: tuple[str, ...]) -> bool:
    """Whether a stop such as "Siegen Hbf" or "Siegen-Weidenau" belongs to one of the places."""
    return any(
        stop.startswith(place) and not stop[len(place) : len(place) + 1].isalpha()
        for place in places
    )


def _verdict(status: TicketStatus, reason: str) -> TicketVerdict:
    return TicketVerdict(status=status, reason=reason)

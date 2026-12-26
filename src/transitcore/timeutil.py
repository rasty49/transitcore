"""Time handling. Internally everything is UTC; Berlin time exists only at the edges."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")


def to_utc(value: datetime) -> datetime:
    """Convert an aware datetime to UTC. Naive datetimes are rejected, never guessed."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"datetime must have a time zone: {value!r}")
    return value.astimezone(UTC)


def to_berlin(value: datetime) -> datetime:
    """Convert an aware datetime to German local time for display or for requests."""
    return to_utc(value).astimezone(BERLIN)


def now_utc() -> datetime:
    return datetime.now(UTC)

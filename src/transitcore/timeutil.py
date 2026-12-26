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


def from_german_clock(value: datetime) -> datetime:
    """Read a time without zone as German local time.

    02:30 does not exist on the night when summer time starts, so it is rejected.
    """
    local = value.replace(tzinfo=BERLIN)
    if to_berlin(local).replace(tzinfo=None) != value:
        raise ValueError(
            f"{value:%H:%M} does not exist on {value:%d %B %Y}: the clock goes forward"
        )
    return local


def now_utc() -> datetime:
    return datetime.now(UTC)

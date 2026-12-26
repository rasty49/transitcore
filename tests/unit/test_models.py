from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from transitcore.models import EventTime, TimeStatus
from transitcore.timeutil import BERLIN, to_berlin, to_utc

PLANNED = datetime(2026, 7, 1, 10, 0, tzinfo=UTC)


def test_timetable_only_is_not_on_time() -> None:
    time = EventTime(planned=PLANNED)
    assert time.status is TimeStatus.SCHEDULED
    assert time.delay is None
    assert time.expected == PLANNED


def test_punctual_prediction_has_zero_delay() -> None:
    time = EventTime(planned=PLANNED, predicted=PLANNED)
    assert time.status is TimeStatus.PREDICTED
    assert time.delay == timedelta(0)


def test_actual_time_beats_prediction() -> None:
    time = EventTime(
        planned=PLANNED,
        predicted=PLANNED + timedelta(minutes=5),
        actual=PLANNED + timedelta(minutes=7),
    )
    assert time.status is TimeStatus.ACTUAL
    assert time.delay == timedelta(minutes=7)


def test_early_departure_has_negative_delay() -> None:
    assert EventTime(planned=PLANNED, predicted=PLANNED - timedelta(minutes=1)).delay == timedelta(
        minutes=-1
    )


def test_cancelled_event_has_no_delay_even_with_prediction() -> None:
    time = EventTime(planned=PLANNED, predicted=PLANNED + timedelta(minutes=5), cancelled=True)
    assert time.status is TimeStatus.CANCELLED
    assert time.delay is None


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EventTime(planned=datetime(2026, 7, 1, 10, 0))  # noqa: DTZ001
    with pytest.raises(ValueError, match="time zone"):
        to_utc(datetime(2026, 7, 1, 10, 0))  # noqa: DTZ001


def test_times_are_stored_in_utc() -> None:
    time = EventTime(planned=datetime(2026, 7, 1, 12, 0, tzinfo=BERLIN))
    assert time.planned == PLANNED
    assert time.planned.tzinfo is UTC


def test_models_are_immutable() -> None:
    with pytest.raises(ValidationError):
        EventTime(planned=PLANNED).cancelled = True  # type: ignore[misc]


def test_status_and_delay_survive_json() -> None:
    dumped = EventTime(planned=PLANNED).model_dump(mode="json")
    assert dumped["status"] == "scheduled"
    assert dumped["delay"] is None


def test_delay_across_spring_clock_change() -> None:
    """01:55 to 03:05 on the wall is ten real minutes: 02:00 to 03:00 does not exist."""
    time = EventTime(
        planned=datetime(2026, 3, 29, 1, 55, tzinfo=BERLIN),
        predicted=datetime(2026, 3, 29, 3, 5, tzinfo=BERLIN),
    )
    assert time.delay == timedelta(minutes=10)


def test_repeated_autumn_hour_stays_distinct() -> None:
    first = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN, fold=0)
    second = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN, fold=1)
    assert to_utc(second) - to_utc(first) == timedelta(hours=1)
    assert to_berlin(to_utc(first)).utcoffset() == timedelta(hours=2)
    assert to_berlin(to_utc(second)).utcoffset() == timedelta(hours=1)

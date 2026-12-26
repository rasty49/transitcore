"""Exceptions raised by TransitCore. Catch ``TransitError`` to handle them all."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from transitcore.models import Stop


class TransitError(Exception):
    """Base class for every error raised by this library."""


class ConfigurationError(TransitError):
    """The library is not configured correctly, or the client is already closed."""


class InvalidArgumentError(TransitError, ValueError):
    """The question itself makes no sense, e.g. a time without a time zone."""


class UnsupportedCapabilityError(TransitError):
    """The chosen provider cannot answer this kind of request."""


class ProviderUnavailableError(TransitError):
    """The provider could not be reached or kept failing after all retries."""


class RateLimitedError(ProviderUnavailableError):
    """The provider asked us to slow down for longer than we are willing to wait."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class InvalidResponseError(TransitError):
    """The provider answered, but not in the format we understand."""


class StopNotFoundError(TransitError):
    """No stop matches the given name or ID."""


class AmbiguousStopError(TransitError):
    """A stop name has no clear match. ``candidates`` holds the options, best first."""

    def __init__(self, query: str, candidates: list[Stop]) -> None:
        names = ", ".join(stop.name for stop in candidates[:3])
        super().__init__(f"No clear match for {query!r}. Did you mean: {names}?")
        self.query = query
        self.candidates = candidates

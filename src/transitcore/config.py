"""Settings, read from ``TRANSITCORE_*`` environment variables or passed directly."""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRANSITCORE_", extra="ignore", use_attribute_docstrings=True
    )

    provider: str = "vrr"
    """Used when no provider is named in code: ``vrr`` or ``demo``."""
    contact: str = ""
    """URL or e-mail address sent to providers in the User-Agent header."""
    timeout_seconds: float = Field(default=20.0, gt=0)
    """Longest wait for one HTTP response."""
    max_attempts: int = Field(default=3, ge=1)
    """Tries per request, for connection problems, 429 and 5xx."""
    max_seconds: float = Field(default=60.0, gt=0)
    """Longest wait in total, including the rate limiter and all retries."""
    rate_per_second: float = Field(default=2.0, gt=0)
    """Average number of requests sent to a provider."""
    rate_burst: int = Field(default=5, ge=1)
    """Requests that may be sent at once before the average applies."""
    cache_entries: int = Field(default=512, ge=0)
    """Answers kept in memory. 0 switches the cache off."""
    vrr_base_url: str = "https://openservice.vrr.de/openservice/"

    @field_validator("contact")
    @classmethod
    def _fits_a_header(cls, value: str) -> str:
        if not (value.isascii() and value.isprintable()):
            raise ValueError("contact is sent as an HTTP header, so it must be plain ASCII")
        return value

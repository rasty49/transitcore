"""Settings, read from ``TRANSITCORE_*`` environment variables or passed directly."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRANSITCORE_", extra="ignore")

    contact: str = ""
    """URL or e-mail address sent to providers in the User-Agent header."""
    timeout_seconds: float = Field(default=20.0, gt=0)
    max_attempts: int = Field(default=3, ge=1)
    rate_per_second: float = Field(default=2.0, gt=0)
    rate_burst: int = Field(default=5, ge=1)
    cache_entries: int = Field(default=512, ge=0)
    vrr_base_url: str = "https://openservice.vrr.de/openservice/"

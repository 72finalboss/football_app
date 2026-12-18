"""The interface every live-feed provider adapter implements."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.services.live_feed.fixture import ExternalFixtureData


@dataclass(frozen=True)
class ProviderCapabilities:
    label: str  # how headlines name the source ("ESPN", "football-data.org")
    full_detail: bool  # events, cards, rosters and shot statistics; False = score & clock only
    competitions: frozenset[str] | None = None  # the competitions it can list (None: whatever it carries)
    default_competitions: tuple[str, ...] | None = None  # listed when a sync names none (None: all it carries)
    live_only: bool = False  # lists only the matches in play right now (no date, no competition filter)


@dataclass(frozen=True)
class FixtureListing:
    """What one `list_fixtures` call returned: the fixtures, and the competitions the provider actually answered for
    (None: every one it was asked for). A competition it failed on is left to the next provider."""

    fixtures: list[ExternalFixtureData]
    answered: frozenset[str] | None = None


class LiveFeedProvider(Protocol):
    name: str  # the provider key: `ExternalFixtureData.provider` and the `live_feed_status` entry
    capabilities: ProviderCapabilities

    def configured(self) -> bool:
        """Whether a sync should list fixtures from it (API key present / public feed enabled)."""
        ...

    async def list_fixtures(self, competitions: Sequence[str] | None, on: date | None) -> FixtureListing:
        """Fixtures of these competitions (None: its defaults) on this day (None: today). Raises
        `FeedUnavailableError` when the provider refused or could not be reached for every competition."""
        ...

    async def refresh(self, ids: Sequence[str]) -> list[ExternalFixtureData]:
        """Current state of these matches (provider match ids); raises `FeedUnavailableError` when none could be
        fetched because the provider refused or could not be reached."""
        ...

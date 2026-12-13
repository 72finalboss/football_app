"""The live feed: syncs fixtures from the configured provider adapters, refreshes followed matches, and records each
provider's health in `live_feed_status` so the app can explain missing live data."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

from app.services.live_feed.api_football import ApiFootballProvider
from app.services.live_feed.espn import EspnProvider
from app.services.live_feed.fixture import ExternalFixtureData, FeedUnavailableError
from app.services.live_feed.football_data import FootballDataProvider
from app.services.live_feed.provider import LiveFeedProvider, ProviderCapabilities
from app.services.live_feed_status import live_feed_status
from app.services.prematch_prior import PreMatchPrior, prematch_prior


def _yyyymmdd(raw: str | None) -> date | None:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) != 8:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
    except ValueError:
        return None


class LiveFeed:
    def __init__(self, providers: Sequence[LiveFeedProvider] | None = None, prior: PreMatchPrior | None = None) -> None:
        """`providers` in sync order (default: football-data.org, API-Football, ESPN). `prior` resolves the default
        adapters' pre-match priors (default: the process-wide one)."""
        self._prior = prior
        self.providers: list[LiveFeedProvider] = list(
            providers
            if providers is not None
            else (FootballDataProvider(prior), ApiFootballProvider(prior), EspnProvider(prior))
        )

    @property
    def prior(self) -> PreMatchPrior:
        return self._prior or prematch_prior()

    def capabilities(self, provider: str) -> ProviderCapabilities:
        hit = next((p for p in self.providers if p.name == provider), None)
        return hit.capabilities if hit is not None else ProviderCapabilities(label=provider, full_detail=False)

    async def sync(self, competitions: Sequence[str] | None = None, date_yyyymmdd: str | None = None) -> list[ExternalFixtureData]:
        """Fixtures from every configured provider, in order. A competition a provider listed successfully is not
        asked of the later ones; a live-only provider joins only an unfiltered sync of today; a fixture a previous
        provider already returned (same home and away names) is skipped."""
        on = _yyyymmdd(date_yyyymmdd)
        fixtures: list[ExternalFixtureData] = []
        seen: set[tuple[str, str]] = set()
        covered: set[str] = set()
        for p in self.providers:
            caps = p.capabilities
            if not p.configured():
                continue
            wanted: list[str] | None
            if caps.live_only:
                if competitions or on is not None:
                    continue
                wanted = None
            else:
                pool = competitions or caps.default_competitions
                if pool is None:
                    wanted = None
                else:
                    wanted = [s for s in pool if (caps.competitions is None or s in caps.competitions) and s not in covered]
                    if not wanted:
                        continue
            try:
                got = await p.list_fixtures(wanted, on)
            except FeedUnavailableError as exc:
                live_feed_status.record_error(p.name, str(exc))
                continue
            live_feed_status.record_ok(p.name, len(got))
            if caps.competitions is not None and not caps.live_only:
                covered |= caps.competitions
            for fx in got:
                key = (fx.home_team.lower(), fx.away_team.lower())
                if key not in seen:
                    seen.add(key)
                    fixtures.append(fx)
        live_feed_status.mark_synced()
        return fixtures

    async def refresh(self, matches: Iterable[tuple[str, str]]) -> list[ExternalFixtureData]:
        """Current state of `(provider, provider match id)` matches, one batch per provider."""
        by_provider: dict[str, list[str]] = {}
        for provider, match_id in matches:
            if match_id:
                by_provider.setdefault(provider, []).append(match_id)
        out: list[ExternalFixtureData] = []
        for p in self.providers:
            ids = by_provider.get(p.name)
            if not ids:
                continue
            try:
                got = await p.refresh(ids)
            except FeedUnavailableError as exc:
                live_feed_status.record_error(p.name, str(exc))
                continue
            live_feed_status.record_ok(p.name, len(got))
            out.extend(got)
        return out

    async def import_espn(self, event_id_or_url: str) -> ExternalFixtureData | None:
        """Any ESPN match by event id or URL (None if ESPN has no such match); raises `FeedUnavailableError` when
        ESPN refused or could not be reached."""
        espn = next((p for p in self.providers if isinstance(p, EspnProvider)), None) or EspnProvider(self._prior)
        try:
            fx = await espn.fetch_match(event_id_or_url)
        except FeedUnavailableError as exc:
            live_feed_status.record_error(espn.name, str(exc))
            raise
        if fx is not None:
            live_feed_status.record_ok(espn.name, 1)
        return fx

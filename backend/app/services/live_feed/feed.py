"""The live feed: syncs fixtures from the configured provider adapters, refreshes followed matches, and records each
provider's health in `live_feed_status` so the app can explain missing live data."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta

from app.services.live_feed.api_football import ApiFootballProvider
from app.services.live_feed.espn import EspnProvider
from app.services.live_feed.fixture import ExternalFixtureData, FeedUnavailableError
from app.services.live_feed.football_data import FootballDataProvider
from app.services.live_feed.provider import LiveFeedProvider, ProviderCapabilities
from app.services.live_feed_status import live_feed_status
from app.services.prematch_prior import PreMatchPrior, prematch_prior

# one match listed by two feeds: kick-offs no further apart than this (feeds date a match by different time zones)
SAME_MATCH_KICKOFF_TOLERANCE = timedelta(days=1)


def same_match_keys(
    a_identity: frozenset[tuple[str, str]],
    a_kickoff: datetime | None,
    b_identity: frozenset[tuple[str, str]],
    b_kickoff: datetime | None,
) -> bool:
    """Whether two fixtures are one match: the same home and away teams (identities sharing a key) and, when both
    kick-offs are known, kick-offs at most a day apart."""
    if not a_identity & b_identity:
        return False
    if a_kickoff is not None and b_kickoff is not None:
        return abs(a_kickoff - b_kickoff) <= SAME_MATCH_KICKOFF_TOLERANCE
    return True


def same_match(a: ExternalFixtureData, b: ExternalFixtureData) -> bool:
    """Whether two feeds' fixtures are one match (`same_match_keys` of their `identity` and kick-off)."""
    return same_match_keys(a.identity, a.kickoff, b.identity, b.kickoff)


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
        """`providers` in sync order, most detailed first (default: ESPN, then the score-and-clock feeds
        football-data.org and API-Football). `prior` resolves the default adapters' pre-match priors (default: the
        process-wide one)."""
        self._prior = prior
        self.providers: list[LiveFeedProvider] = list(
            providers
            if providers is not None
            else (EspnProvider(prior), FootballDataProvider(prior), ApiFootballProvider(prior))
        )

    @property
    def prior(self) -> PreMatchPrior:
        return self._prior or prematch_prior()

    def capabilities(self, provider: str) -> ProviderCapabilities:
        hit = next((p for p in self.providers if p.name == provider), None)
        return hit.capabilities if hit is not None else ProviderCapabilities(label=provider, full_detail=False)

    def identity(self, fx: ExternalFixtureData) -> frozenset[tuple[str, str]]:
        """The (home, away) team keys `fx` matches by across feeds (`PreMatchPrior.team_keys`, both spellings)."""
        comp = fx.league_slug or None
        home = self.prior.team_keys(comp, fx.home_team, fx.home_alt_name)
        away = self.prior.team_keys(comp, fx.away_team, fx.away_alt_name)
        return frozenset((h, a) for h in home for a in away)

    async def sync(self, competitions: Sequence[str] | None = None, date_yyyymmdd: str | None = None) -> list[ExternalFixtureData]:
        """Fixtures from every configured provider, in order (most detailed first). A competition a provider
        answered for is not asked of the later ones, and one it failed on is (a provider with no default list is
        asked for the competitions it carries that nobody answered for); a live-only provider joins only an
        unfiltered sync of today; a fixture of a match a previous provider already returned (`same_match`) is
        skipped. Each fixture comes back with its `identity` set."""
        on = _yyyymmdd(date_yyyymmdd)
        fixtures: list[ExternalFixtureData] = []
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
                pool = competitions or caps.default_competitions or caps.competitions
                if pool is None:
                    wanted = None
                else:
                    wanted = [s for s in pool if (caps.competitions is None or s in caps.competitions) and s not in covered]
                    if not wanted:
                        continue
            try:
                listing = await p.list_fixtures(wanted, on)
            except FeedUnavailableError as exc:
                live_feed_status.record_error(p.name, str(exc))
                continue
            live_feed_status.record_ok(p.name, len(listing.fixtures))
            if not caps.live_only:
                answered = listing.answered if listing.answered is not None else (wanted or ())
                covered.update(answered)
            for fx in listing.fixtures:
                fx.identity = self.identity(fx)
                if not any(same_match(fx, kept) for kept in fixtures):
                    fixtures.append(fx)
        live_feed_status.mark_synced()
        return fixtures

    async def refresh(self, matches: Iterable[tuple[str, str]]) -> list[ExternalFixtureData]:
        """Current state of `(provider, provider match id)` matches, one batch per provider, the providers at the
        same time."""
        by_provider: dict[str, list[str]] = {}
        for provider, match_id in matches:
            if match_id:
                by_provider.setdefault(provider, []).append(match_id)

        async def one(p: LiveFeedProvider, ids: list[str]) -> list[ExternalFixtureData]:
            try:
                got = await p.refresh(ids)
            except FeedUnavailableError as exc:
                live_feed_status.record_error(p.name, str(exc))
                return []
            live_feed_status.record_ok(p.name, len(got))
            return got

        batches = await asyncio.gather(
            *(one(p, by_provider[p.name]) for p in self.providers if by_provider.get(p.name))
        )
        return [fx for batch in batches for fx in batch]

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

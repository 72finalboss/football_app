"""API-Football v3 adapter (https://www.api-football.com/documentation-v3), used when FOOTBALL_API_KEY is set.

A sync lists the matches in play right now (`/fixtures?live=all`); the live poller refreshes the ones the app follows
by id (`/fixtures?ids=a-b-c`, at most 20 per request). Fixtures carry score and clock only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Any

import httpx

from app.config import get_settings
from app.engine.competitions import slug_for_api_football
from app.engine.fitted_params import default_added_time
from app.schemas.match_schema import MatchStateSnapshot, MatchStatus
from app.services.live_feed.fixture import (
    ExternalFixtureData,
    FeedUnavailableError,
    abbr,
    competition_labels,
    final_whistle,
    parse_kickoff,
)
from app.services.live_feed.provider import FixtureListing, ProviderCapabilities
from app.services.prematch_prior import PreMatchPrior, prematch_prior

PROVIDER = "api-football"
MAX_IDS_PER_REQUEST = 20

# fixture.status.short -> app status (everything else is in play: 1H, HT, 2H, ET, BT, P, SUSP, INT, LIVE)
_FINISHED = frozenset({"FT", "AET", "PEN", "AWD", "WO"})
_NOT_STARTED = frozenset({"TBD", "NS", "PST", "CANC", "ABD"})
_EXTRA_TIME = frozenset({"ET", "BT", "P", "AET", "PEN"})


def _iso_day(raw: Any) -> str | None:
    txt = str(raw or "").strip()
    return txt[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", txt) else None


def _status(short: str) -> MatchStatus:
    if short in _FINISHED:
        return "ft"
    if short in _NOT_STARTED:
        return "pre_match"
    return "live"


async def api_football_fixture(item: dict[str, Any], prior: PreMatchPrior | None = None) -> ExternalFixtureData | None:
    """One `/fixtures` response item -> ExternalFixtureData (None without an id or team names)."""
    fix = item.get("fixture") or {}
    league = item.get("league") or {}
    teams = item.get("teams") or {}
    goals = item.get("goals") or {}
    fid = str(fix.get("id", ""))
    h_name = (teams.get("home") or {}).get("name")
    a_name = (teams.get("away") or {}).get("name")
    if not fid or not h_name or not a_name:
        return None
    slug = slug_for_api_football(league.get("id")) or ""
    status_info = fix.get("status") or {}
    short = str(status_info.get("short") or "LIVE").upper()
    status = _status(short)
    extra = status_info.get("extra")
    est = await (prior or prematch_prior()).resolve(
        slug or None, h_name, a_name, _iso_day(fix.get("date")), completed=status == "ft"
    )
    lam_h0, lam_a0 = est.lambdas
    league_vi, league_en = competition_labels(slug, str(league.get("name") or "Football"))
    home_goals, away_goals = goals.get("home"), goals.get("away")
    total = 120 if short in _EXTRA_TIME else 90
    minute = float(status_info.get("elapsed") or 0)
    added = int(extra) if isinstance(extra, int) and extra >= 0 else default_added_time()
    if status == "ft":
        # the final whistle: the stoppage played when the feed gives it, else none left to play (the result stands)
        minute, added = final_whistle(total, minute + (extra if isinstance(extra, int) and extra >= 0 else 0))
    return ExternalFixtureData(
        match_id=f"ext-{fid}",
        league_vi=league_vi,
        league_en=league_en,
        home_team=h_name,
        away_team=a_name,
        home_short=abbr(h_name),
        away_short=abbr(a_name),
        current_minute=minute,
        added_time=added,
        status=status,
        state=MatchStateSnapshot(
            home_goals=home_goals if isinstance(home_goals, int) else 0,
            away_goals=away_goals if isinstance(away_goals, int) else 0,
        ),
        league_slug=slug,
        total_minutes=total,
        lambda_home_pre=lam_h0,
        prior=est.info(),
        lambda_away_pre=lam_a0,
        provider=PROVIDER,
        provider_match_id=fid,
        kickoff=parse_kickoff(fix.get("date")),
        events_known=False,  # score and clock only
    )


class ApiFootballProvider:
    name = PROVIDER
    capabilities = ProviderCapabilities(label="API-Football", full_detail=False, live_only=True)

    def __init__(self, prior: PreMatchPrior | None = None) -> None:
        self.prior = prior

    def configured(self) -> bool:
        return bool(get_settings().football_api_key)

    async def _get(self, params: dict[str, str]) -> list[ExternalFixtureData]:
        settings = get_settings()
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(
                    f"{settings.football_api_base_url}/fixtures",
                    params=params,
                    headers={"x-apisports-key": settings.football_api_key},
                )
        except httpx.HTTPError as exc:
            raise FeedUnavailableError(f"network error: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise FeedUnavailableError(f"HTTP {resp.status_code}")
        try:
            items = list(resp.json().get("response") or [])
        except ValueError as exc:
            raise FeedUnavailableError("invalid JSON") from exc
        out = []
        for item in items:
            fx = await api_football_fixture(item, self.prior)
            if fx is not None:
                out.append(fx)
        return out

    async def list_fixtures(self, competitions: Sequence[str] | None, on: date | None) -> FixtureListing:
        return FixtureListing(await self._get({"live": "all"}))

    async def refresh(self, ids: Sequence[str]) -> list[ExternalFixtureData]:
        if not ids or not self.configured():
            return []
        out: list[ExternalFixtureData] = []
        for lo in range(0, len(ids), MAX_IDS_PER_REQUEST):
            out.extend(await self._get({"ids": "-".join(ids[lo : lo + MAX_IDS_PER_REQUEST])}))
        return out

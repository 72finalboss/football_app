"""football-data.org v4 adapter (https://www.football-data.org/documentation/quickstart).

Used when FOOTBALL_DATA_API_TOKEN is set. One `/matches` request returns every fixture of the permitted competitions
for a date range, so a sync costs a single request (free tier: 10 requests/minute). The free tier carries scores and
status only — no goal minutes, cards or shot statistics — so these fixtures update the in-play model from score and
clock alone; nothing else is invented.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.config import get_settings
from app.engine.competitions import COMPETITIONS, football_data_org_code, slug_for_football_data_org
from app.engine.fitted_params import default_added_time, get_fitted_params
from app.schemas.match_schema import MatchStateSnapshot, MatchStatus
from app.services.live_feed.fixture import (
    ExternalFixtureData,
    FeedUnavailableError,
    abbr,
    competition_labels,
    final_whistle,
)
from app.services.live_feed.provider import ProviderCapabilities
from app.services.prematch_prior import PreMatchPrior, TeamRef, prematch_prior

logger = logging.getLogger(__name__)

PROVIDER = "football-data.org"


_STATUS_MAP: dict[str, MatchStatus] = {
    "SCHEDULED": "pre_match",
    "TIMED": "pre_match",
    "IN_PLAY": "live",
    "PAUSED": "live",  # half-time break
    "FINISHED": "ft",
    "AWARDED": "ft",
}
# Laws of the Game, Law 7: the half-time interval must not exceed 15 minutes.
HALF_TIME_INTERVAL_MIN = 15.0


def _stoppage_means() -> tuple[float, float]:
    """Mean first / second-half stoppage minutes measured on the StatsBomb training matches."""
    fp = get_fitted_params()
    return fp.mean_stoppage_1h_min, fp.mean_stoppage_2h_min


def parse_utc(raw: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def estimate_minute(kickoff: datetime, now: datetime, paused: bool) -> float:
    """Match minute from the kick-off time when the feed gives no clock: first half runs from kick-off; the second
    half starts after the mean first-half stoppage plus the 15-minute interval (Law 7), and runs on until the feed
    reports the match finished, to the 99th percentile of second-half stoppage at most (so a stale feed does not push
    the clock on indefinitely). Marked as an estimate."""
    if paused:
        return 45.0
    elapsed = max(0.0, (now - kickoff).total_seconds() / 60.0)
    stop_1h, _stop_2h = _stoppage_means()
    if elapsed <= 45.0 + stop_1h:
        return min(45.0, elapsed)
    second = elapsed - stop_1h - HALF_TIME_INTERVAL_MIN
    return max(45.0, min(90.0 + get_fitted_params().stoppage_2h_remaining.p99_min, second))


def _score_pair(score: dict[str, Any], key: str) -> tuple[int, int] | None:
    pair = score.get(key) or {}
    h, a = pair.get("home"), pair.get("away")
    return (int(h), int(a)) if h is not None and a is not None else None


def parse_football_data_match(m: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
    """One football-data.org match -> plain fields (None for postponed / cancelled / malformed matches)."""
    status = _STATUS_MAP.get(str(m.get("status") or ""))
    kickoff = parse_utc(m.get("utcDate"))
    home, away = m.get("homeTeam") or {}, m.get("awayTeam") or {}
    if status is None or kickoff is None or not home.get("name") or not away.get("name") or not m.get("id"):
        return None
    score = m.get("score") or {}
    duration = str(score.get("duration") or "REGULAR")
    # 'fullTime' includes extra time (and, for shoot-outs, penalties); the 90' model needs the regular-time score
    goals = (_score_pair(score, "regularTime") if duration != "REGULAR" else None) or _score_pair(score, "fullTime")
    if goals is None:
        goals = (0, 0)
    now = now or datetime.now(UTC)
    minute_feed = m.get("minute")
    estimated = False
    if status == "live":
        try:
            minute = float(minute_feed) if minute_feed is not None else None
        except (TypeError, ValueError):
            minute = None
        if minute is None:
            minute, estimated = estimate_minute(kickoff, now, str(m.get("status")) == "PAUSED"), True
    elif status == "ft":
        minute = 90.0
    else:
        minute = 0.0
    injury = m.get("injuryTime")
    injury_min = int(injury) if isinstance(injury, int | float) and injury >= 0 else None
    added = injury_min if injury_min is not None else default_added_time()
    if status == "ft":
        # the final whistle: the stoppage played when the feed gives it, else none left to play (the result stands)
        minute, added = final_whistle(90, 90.0 + (injury_min or 0))
    comp = m.get("competition") or {}
    code = str(comp.get("code") or "")
    return {
        "id": str(m["id"]),
        "competition_code": code,
        "competition_name": str(comp.get("name") or code or "Football"),
        "league_slug": slug_for_football_data_org(code) or "",
        "kickoff": kickoff,
        "status": status,
        "minute": minute,
        "minute_estimated": estimated,
        "added_time": added,
        "home_name": str(home.get("name")),
        "home_short_name": str(home.get("shortName") or home.get("name")),
        "home_tla": str(home.get("tla") or "")[:4].upper(),
        "away_name": str(away.get("name")),
        "away_short_name": str(away.get("shortName") or away.get("name")),
        "away_tla": str(away.get("tla") or "")[:4].upper(),
        "state": MatchStateSnapshot(home_goals=goals[0], away_goals=goals[1]),
        "knockout": str(m.get("stage") or "REGULAR_SEASON") not in ("REGULAR_SEASON", "GROUP_STAGE", "LEAGUE_STAGE"),
    }


async def fetch_football_data_matches(
    date_from: date | None = None,
    date_to: date | None = None,
    codes: list[str] | None = None,
    ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Raw matches from football-data.org; raises `FeedUnavailableError` when the token is missing or the request
    failed."""
    settings = get_settings()
    if not settings.football_data_api_token:
        raise FeedUnavailableError("FOOTBALL_DATA_API_TOKEN is not set")
    params: dict[str, str] = {}
    if ids:
        params["ids"] = ",".join(ids)
    else:
        if date_from:
            params["dateFrom"] = date_from.isoformat()
        if date_to:
            params["dateTo"] = date_to.isoformat()
        if codes:
            params["competitions"] = ",".join(codes)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{settings.football_data_base_url.rstrip('/')}/matches",
                params=params,
                headers={"X-Auth-Token": settings.football_data_api_token},
            )
    except httpx.HTTPError as exc:
        raise FeedUnavailableError(f"network error: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        try:
            detail = str(resp.json().get("message") or "")[:200]
        except ValueError:
            detail = ""
        raise FeedUnavailableError(f"HTTP {resp.status_code} {detail}".strip())
    try:
        matches = list(resp.json().get("matches") or [])
    except ValueError as exc:
        raise FeedUnavailableError("invalid JSON") from exc
    return matches


async def football_data_fixture(parsed: dict[str, Any], prior: PreMatchPrior | None = None) -> ExternalFixtureData:
    """A parsed football-data.org match (`parse_football_data_match`) -> ExternalFixtureData."""
    slug = parsed["league_slug"]
    est = await (prior or prematch_prior()).resolve(
        slug or None,
        TeamRef(parsed["home_name"], parsed["home_short_name"]),
        TeamRef(parsed["away_name"], parsed["away_short_name"]),
        parsed["kickoff"].date().isoformat(),
        completed=parsed["status"] == "ft",
    )
    lam_h0, lam_a0 = est.lambdas
    league_vi, league_en = competition_labels(slug, parsed["competition_name"])
    return ExternalFixtureData(
        match_id=f"fd-{parsed['id']}",
        league_vi=league_vi,
        league_en=league_en,
        home_team=parsed["home_short_name"],
        away_team=parsed["away_short_name"],
        home_short=parsed["home_tla"] or abbr(parsed["home_name"]),
        away_short=parsed["away_tla"] or abbr(parsed["away_name"]),
        current_minute=parsed["minute"],
        added_time=parsed["added_time"],
        status=parsed["status"],
        state=parsed["state"],
        league_slug=slug,
        lambda_home_pre=lam_h0,
        prior=est.info(),
        lambda_away_pre=lam_a0,
        knockout_enabled=parsed["knockout"],
        provider=PROVIDER,
        provider_match_id=parsed["id"],
        minute_estimated=parsed["minute_estimated"],
    )


class FootballDataProvider:
    """football-data.org as a `LiveFeedProvider`: one request lists or refreshes every match it is asked for."""

    name = PROVIDER
    capabilities = ProviderCapabilities(
        label="football-data.org",
        full_detail=False,
        competitions=frozenset(c.slug for c in COMPETITIONS if c.football_data_org),
    )

    def __init__(self, prior: PreMatchPrior | None = None) -> None:
        self.prior = prior

    def configured(self) -> bool:
        return bool(get_settings().football_data_api_token)

    async def _fixtures(self, raw: list[dict[str, Any]]) -> list[ExternalFixtureData]:
        now = datetime.now(UTC)
        out = []
        for m in raw:
            parsed = parse_football_data_match(m, now=now)
            if parsed is not None:
                out.append(await football_data_fixture(parsed, self.prior))
        return out

    async def list_fixtures(self, competitions: Sequence[str] | None, on: date | None) -> list[ExternalFixtureData]:
        codes = None
        if competitions:
            codes = sorted({c for c in (football_data_org_code(s) for s in competitions) if c})
            if not codes:
                return []
        raw = await fetch_football_data_matches(
            date_from=on, date_to=(on + timedelta(days=1)) if on else None, codes=codes
        )
        return await self._fixtures(raw)

    async def refresh(self, ids: Sequence[str]) -> list[ExternalFixtureData]:
        if not ids or not self.configured():
            return []
        return await self._fixtures(await fetch_football_data_matches(ids=list(ids)))

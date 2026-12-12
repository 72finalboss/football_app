"""football-data.org v4 live-score provider (https://www.football-data.org/documentation/quickstart).

Used when FOOTBALL_DATA_API_TOKEN is set. One `/matches` request returns every fixture of the permitted competitions
for a date range, so a sync costs a single request (free tier: 10 requests/minute). The free tier carries scores and
status only — no goal minutes, cards or shot statistics — so these fixtures update the in-play model from score and
clock alone; nothing else is invented.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.config import get_settings
from app.engine.calibration_loader import default_added_time, get_calibrated_params
from app.schemas.match_schema import MatchStateSnapshot, MatchStatus
from app.services.live_feed_status import live_feed_status

logger = logging.getLogger(__name__)

PROVIDER = "football-data.org"

# football-data.org competition code -> ESPN-style slug used by the pre-match prior resolvers
FD_CODE_TO_SLUG: dict[str, str] = {
    "PL": "eng.1",
    "ELC": "eng.2",
    "PD": "esp.1",
    "BL1": "ger.1",
    "SA": "ita.1",
    "FL1": "fra.1",
    "DED": "ned.1",
    "PPL": "por.1",
    "BSA": "bra.1",
    "CL": "uefa.champions",
    "EC": "uefa.euro",
    "WC": "fifa.world",
    "CLI": "conmebol.libertadores",
}
SLUG_TO_FD_CODE = {slug: code for code, slug in FD_CODE_TO_SLUG.items()}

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
    p = get_calibrated_params()
    return float(p.get("mean_stoppage_1h_min", 0.0)), float(p.get("mean_stoppage_2h_min", 0.0))




def parse_utc(raw: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def estimate_minute(kickoff: datetime, now: datetime, paused: bool) -> float:
    """Match minute from the kick-off time when the feed gives no clock: first half runs from kick-off; the second
    half starts after the mean first-half stoppage plus the 15-minute interval (Law 7). Marked as an estimate."""
    if paused:
        return 45.0
    elapsed = max(0.0, (now - kickoff).total_seconds() / 60.0)
    stop_1h, stop_2h = _stoppage_means()
    if elapsed <= 45.0 + stop_1h:
        return min(45.0, elapsed)
    second = elapsed - stop_1h - HALF_TIME_INTERVAL_MIN
    return max(45.0, min(90.0 + stop_2h, second))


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
    comp = m.get("competition") or {}
    code = str(comp.get("code") or "")
    return {
        "id": str(m["id"]),
        "competition_code": code,
        "competition_name": str(comp.get("name") or code or "Football"),
        "league_slug": FD_CODE_TO_SLUG.get(code, ""),
        "kickoff": kickoff,
        "status": status,
        "minute": float(minute),
        "minute_estimated": estimated,
        "added_time": int(injury) if isinstance(injury, int | float) and injury >= 0 else default_added_time(),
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
) -> list[dict[str, Any]] | None:
    """Raw matches from football-data.org (None when the token is missing or the request failed)."""
    settings = get_settings()
    if not settings.football_data_api_token:
        return None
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
        live_feed_status.record_error(PROVIDER, f"network error: {type(exc).__name__}")
        return None
    if resp.status_code != 200:
        try:
            detail = str(resp.json().get("message") or "")[:200]
        except ValueError:
            detail = ""
        live_feed_status.record_error(PROVIDER, f"HTTP {resp.status_code} {detail}".strip())
        return None
    try:
        matches = list(resp.json().get("matches") or [])
    except ValueError:
        live_feed_status.record_error(PROVIDER, "invalid JSON")
        return None
    live_feed_status.record_ok(PROVIDER, len(matches))
    return matches

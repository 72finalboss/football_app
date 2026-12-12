"""Async Loader & In-Process Cache for Leak-Free National-Team Pre-Match Priors.

Fetches the CC0 full-international results CSV (`martj42/international_results`, ~3.5 MB) at most every 12 hours,
builds an `InternationalRatingsIndex` (Elo x neutral-aware time-decayed Poisson GLM) using the Elo->goals link and
blend weight fitted by `scripts/fit_and_backtest.py` (`calibrated_params.json -> international_prior`), and answers
synchronous `(lambda_H^0, lambda_A^0)` lookups for the ESPN / StatsBomb parsers.

Ratings for any fixture only ever use results dated strictly before kickoff (and before the dataset's own date for
that fixture), so finished-match imports are scored with the same leak-free prior the backtest validates.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime

import httpx

from app.engine.calibration_loader import get_calibrated_params
from app.engine.international_ratings import (
    INTERNATIONAL_RESULTS_URL,
    HostSide,
    InternationalPriorConfig,
    InternationalRatingsIndex,
    parse_international_results_csv,
)

_REFRESH_SECONDS = 12 * 3600
_RETRY_AFTER_FAIL_SECONDS = 600

_INDEX: InternationalRatingsIndex | None = None
_LOADED_AT: float = 0.0
_LAST_FAIL: float = -1e9
_LOCK = asyncio.Lock()

# ESPN men's senior national-team competitions (prefix match). Women's & youth feeds are excluded explicitly
# because the results dataset only covers men's full internationals.
_NATIONAL_SLUG_PREFIXES: tuple[str, ...] = (
    "fifa.world",
    "fifa.friendly",
    "fifa.confederations",
    "uefa.euro",
    "uefa.nations",
    "conmebol.america",
    "caf.nations",
    "afc.asian",
    "concacaf.gold",
    "concacaf.nations",
)
_EXCLUDED_SLUG_TOKENS: tuple[str, ...] = ("wwc", "weuro", "women", "u17", "u19", "u20", "u21", "u23", "olympic")
_MAJOR_FINALS_SLUGS = frozenset(
    {"fifa.world", "uefa.euro", "conmebol.america", "caf.nations", "afc.asian", "concacaf.gold", "fifa.confederations"}
)

# StatsBomb Open Data men's national-team competitions -> equivalent ESPN slug (all are major finals)
STATSBOMB_NATIONAL_TEAM_SLUGS: dict[int, str] = {
    43: "fifa.world",
    55: "uefa.euro",
    223: "conmebol.america",
    1267: "caf.nations",
}


def is_national_team_competition(league_slug: str | None) -> bool:
    s = (league_slug or "").strip().lower()
    if not s or any(tok in s for tok in _EXCLUDED_SLUG_TOKENS) or ".w." in f".{s}." or s.endswith(".w"):
        return False
    return s.startswith(_NATIONAL_SLUG_PREFIXES)


def is_major_finals_competition(league_slug: str | None) -> bool:
    return (league_slug or "").strip().lower() in _MAJOR_FINALS_SLUGS


def _build_index(csv_text: str) -> InternationalRatingsIndex:
    cfg = InternationalPriorConfig.from_calibrated_params(get_calibrated_params())
    index = InternationalRatingsIndex(parse_international_results_csv(csv_text), config=cfg)
    today = datetime.now(UTC).date()
    index.elo_before(today)  # warm the two expensive caches off the event loop
    index.glm_before(today)
    return index


async def get_international_ratings_index(force_refresh: bool = False) -> InternationalRatingsIndex | None:
    """Return the cached national-team ratings index, (re)loading it at most every 12 h; None if unreachable."""
    global _INDEX, _LOADED_AT, _LAST_FAIL
    now = time.monotonic()
    if _INDEX is not None and not force_refresh and now - _LOADED_AT < _REFRESH_SECONDS:
        return _INDEX
    if _INDEX is None and not force_refresh and now - _LAST_FAIL < _RETRY_AFTER_FAIL_SECONDS:
        return None
    async with _LOCK:
        if _INDEX is not None and not force_refresh and time.monotonic() - _LOADED_AT < _REFRESH_SECONDS:
            return _INDEX
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.get(INTERNATIONAL_RESULTS_URL)
                resp.raise_for_status()
                csv_text = resp.text
            _INDEX = await asyncio.to_thread(_build_index, csv_text)
            _LOADED_AT = time.monotonic()
        except Exception:
            _LAST_FAIL = time.monotonic()
    return _INDEX


def set_international_ratings_index(index: InternationalRatingsIndex | None) -> None:
    """Install (or clear) the in-process index directly — used by tests and offline tooling."""
    global _INDEX, _LOADED_AT
    _INDEX = index
    _LOADED_AT = time.monotonic() if index is not None else 0.0


def get_cached_international_priors_sync(
    home_team: str,
    away_team: str,
    match_date: date | datetime | str | None = None,
    neutral_site: bool | None = None,
    league_slug: str | None = None,
) -> tuple[float, float] | None:
    """Leak-free national-team `(lambda_H^0, lambda_A^0)` from the in-memory index, or None if unavailable.

    Venue: the results dataset's own record wins for already-played fixtures; otherwise ESPN's `neutralSite`;
    otherwise major finals are treated as neutral and every other international as a true home match.
    """
    index = _INDEX
    if index is None:
        return None
    try:
        on_date = match_date if match_date else datetime.now(UTC).date()
        cutoff, venue = index.fixture_context(home_team, away_team, on_date)
        major = is_major_finals_competition(league_slug)
        host: HostSide
        if venue != "unknown":
            host = venue  # type: ignore[assignment]
        elif neutral_site is True:
            host = None
        elif neutral_site is False:
            host = "home"
        else:
            host = None if major else "home"
        pair = index.predict_lambdas(home_team, away_team, cutoff, host=host, major=major)
    except Exception:
        return None
    if pair is None:
        return None
    return round(pair[0], 2), round(pair[1], 2)

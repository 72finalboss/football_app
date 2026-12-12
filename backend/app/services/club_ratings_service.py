"""Async Loader & In-Process Cache for Leak-Free Club Pre-Match Priors.

Downloads the football-data.co.uk league results covering the club GLM window (top two tiers of the main European
leagues plus single-file leagues such as MLS / Liga MX / Brasileirão) at most every 12 hours, builds a
`ClubRatingsIndex` with the hyper-parameters fitted by `scripts/fit_and_backtest.py`
(`calibrated_params.json -> club_prior`) and the club-name aliases it learned (`app/data/club_name_aliases.json`),
and answers synchronous `(lambda_H^0, lambda_A^0)` lookups for the ESPN parsers.

Every lookup only uses results dated strictly before kickoff (and before the dataset's own date for that fixture),
so replaying a finished match never lets the match, or anything after it, into its own prior.

The same files carry shot counts (HS / AS / HST / AST) for the main European divisions; when the calibration adopts
shot-based form (`club_prior.shots.stat`), a second GLM on those counts feeds the prior wherever both clubs have them.
Adopted short-term adjustments (`club_prior.adjustments`: last-5 form, promotion) are computed from the same index at
prediction time, from each club's league matches before kick-off.

When the calibration enables cup linking (`club_prior.elo.cup_k` / `club_prior.glm.country_tau`), the European cup
results of the same seasons (openfootball/champions-league) are downloaded too, resolved to club ids with the learned
aliases and added to the index so clubs from different leagues are compared on one scale.

Historical StatsBomb club matches are served from `app/data/statsbomb_club_priors.json`, precomputed by the same
calibration run with the full football-data history.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

from app.engine.calibration_loader import get_calibrated_params
from app.engine.club_ratings import (
    ALL_DIVISIONS,
    CROSS_LEAGUE_ESPN_SLUGS,
    CUP_FIRST_SEASON,
    ESPN_SLUG_TO_CUP,
    ESPN_SLUG_TO_DIVISION,
    EXTRA_LEAGUES,
    MAIN_DIVISIONS,
    OPENFOOTBALL_CUP_FILES,
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    CupFixture,
    football_data_url,
    openfootball_cup_url,
    parse_football_data_csv,
    parse_openfootball_cup_txt,
    resolve_cup_fixtures,
)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
ALIASES_PATH = _DATA_DIR / "club_name_aliases.json"
SB_CLUB_PRIORS_PATH = _DATA_DIR / "statsbomb_club_priors.json"

_REFRESH_SECONDS = 12 * 3600
_RETRY_AFTER_FAIL_SECONDS = 600
_MAX_PARALLEL_DOWNLOADS = 4

_INDEX: ClubRatingsIndex | None = None
_LOADED_AT: float = 0.0
_LAST_FAIL: float = -1e9
_LOCK = asyncio.Lock()


@lru_cache(maxsize=1)
def load_club_aliases() -> dict[str, str]:
    try:
        return dict(json.loads(ALIASES_PATH.read_text(encoding="utf-8")).get("aliases", {}))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _load_statsbomb_club_priors() -> dict[str, list[float]]:
    try:
        return dict(json.loads(SB_CLUB_PRIORS_PATH.read_text(encoding="utf-8")).get("priors", {}))
    except (OSError, ValueError):
        return {}


def get_statsbomb_club_prior(statsbomb_match_id: int) -> tuple[float, float] | None:
    """Precomputed leak-free club prior for a StatsBomb match id (None if the match is not covered)."""
    hit = _load_statsbomb_club_priors().get(str(int(statsbomb_match_id)))
    if not hit:
        return None
    return round(float(hit[0]), 2), round(float(hit[1]), 2)


def is_club_rating_competition(league_slug: str | None) -> bool:
    s = (league_slug or "").strip().lower()
    return s in ESPN_SLUG_TO_DIVISION or s in CROSS_LEAGUE_ESPN_SLUGS


def _season_start(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def _download_jobs(today: date, window_days: int) -> list[tuple[str, int | None]]:
    first = _season_start(today - timedelta(days=window_days + 30))
    last = _season_start(today)
    jobs: list[tuple[str, int | None]] = [(div, y) for div in MAIN_DIVISIONS for y in range(first, last + 1)]
    jobs += [(div, None) for div in EXTRA_LEAGUES]
    return jobs


async def _fetch_results(today: date, window_days: int) -> list[ClubResult]:
    sem = asyncio.Semaphore(_MAX_PARALLEL_DOWNLOADS)
    cutoff = today - timedelta(days=window_days + 30)

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:

        async def _one(div: str, y: int | None) -> list[ClubResult]:
            async with sem:
                resp = await client.get(football_data_url(div, y))
            if resp.status_code == 404:
                return []  # a division / season that does not exist yet
            resp.raise_for_status()
            text = resp.content.decode("utf-8", errors="replace")
            return [r for r in parse_football_data_csv(text, div) if r.match_date >= cutoff]

        parts = await asyncio.gather(*(_one(d, y) for d, y in _download_jobs(today, window_days)))
    return [r for part in parts for r in part]


async def _fetch_cup_fixtures(today: date, window_days: int) -> list[CupFixture]:
    """European cup matches of the seasons covering the GLM window (missing files are skipped)."""
    first = max(CUP_FIRST_SEASON, _season_start(today - timedelta(days=window_days + 30)))
    last = _season_start(today)
    sem = asyncio.Semaphore(_MAX_PARALLEL_DOWNLOADS)
    jobs = [(y, code, comp) for y in range(first, last + 1) for code, comp in OPENFOOTBALL_CUP_FILES.items()]

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:

        async def _one(y: int, code: str, comp: str) -> list[CupFixture]:
            async with sem:
                resp = await client.get(openfootball_cup_url(y, code))
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            return parse_openfootball_cup_txt(resp.content.decode("utf-8", errors="replace"), comp, y)

        parts = await asyncio.gather(*(_one(y, c, comp) for y, c, comp in jobs))
    return [f for part in parts for f in part]


def _build_index(results: list[ClubResult], cups: list[CupFixture] | None = None) -> ClubRatingsIndex:
    cfg = ClubPriorConfig.from_calibrated_params(get_calibrated_params())
    aliases = load_club_aliases()
    cup_results: list[ClubResult] = []
    if cups and cfg.uses_cups:
        cup_results, _stats = resolve_cup_fixtures(ClubRatingsIndex(results, aliases=aliases), cups)
    index = ClubRatingsIndex(results + cup_results, config=cfg, aliases=aliases)
    today = datetime.now(UTC).date()
    index.elo_before(today)  # warm the expensive caches off the event loop
    index.glm_before(today)
    index.shots_before(today)  # None unless the calibration adopted shot-based form
    return index


async def get_club_ratings_index(force_refresh: bool = False) -> ClubRatingsIndex | None:
    """Return the cached club ratings index, (re)loading it at most every 12 h; None if unreachable."""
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
            cfg = ClubPriorConfig.from_calibrated_params(get_calibrated_params())
            today = datetime.now(UTC).date()
            results = await _fetch_results(today, int(cfg.glm_window_days))
            if not results:
                raise RuntimeError("no club results downloaded")
            cups: list[CupFixture] = []
            if cfg.uses_cups:
                try:
                    cups = await _fetch_cup_fixtures(today, int(cfg.glm_window_days))
                except Exception:
                    cups = []  # cup data unavailable: leagues fall back to equal strength (δ = 0)
            _INDEX = await asyncio.to_thread(_build_index, results, cups)
            _LOADED_AT = time.monotonic()
        except Exception:
            _LAST_FAIL = time.monotonic()
    return _INDEX


def set_club_ratings_index(index: ClubRatingsIndex | None) -> None:
    """Install (or clear) the in-process index directly — used by tests and offline tooling."""
    global _INDEX, _LOADED_AT
    _INDEX = index
    _LOADED_AT = time.monotonic() if index is not None else 0.0


def get_cached_club_priors_sync(
    home_team: str,
    away_team: str,
    match_date: date | datetime | str | None = None,
    league_slug: str | None = None,
    neutral_site: bool | None = None,
) -> tuple[float, float] | None:
    """Leak-free club `(lambda_H^0, lambda_A^0)` from the in-memory index, or None if unavailable.

    Domestic slugs pin the fixture to its division (and the clubs to that country); European cup slugs use the cup's
    scoring bases and the league-strength offsets learned from earlier cup results (when the calibration enables
    them), treating the match as neutral only when ESPN or the cup data flags a neutral venue (finals).
    """
    index = _INDEX
    slug = (league_slug or "").strip().lower()
    if index is None or not is_club_rating_competition(slug):
        return None
    division = ESPN_SLUG_TO_DIVISION.get(slug) or ESPN_SLUG_TO_CUP.get(slug)
    country = ALL_DIVISIONS[division][0] if division in ALL_DIVISIONS else None
    try:
        on_date: Any = match_date if match_date else datetime.now(UTC).date()
        pair = index.predict_lambdas(
            home_team, away_team, on_date, neutral=bool(neutral_site), division=division, country=country
        )
    except Exception:
        return None
    if pair is None:
        return None
    return round(pair[0], 2), round(pair[1], 2)

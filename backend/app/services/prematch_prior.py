"""Pre-match prior: the leak-free `(lambda_H^0, lambda_A^0)` every match starts from, and where it came from.

`PreMatchPrior.resolve(competition, home, away, kickoff, ...)` is the one entry point for live / imported fixtures;
`resolve_statsbomb(...)` serves StatsBomb Open Data imports. Every source only sees results from before kickoff:

  1. National-team fixtures: Elo x time-decayed Poisson GLM over full-international results
     (`martj42/international_results`, CC0).
  2. Club fixtures in a covered league / European cup: Elo x division-aware Poisson GLM over football-data.co.uk
     league results (plus the European cup results of the same seasons when the calibration links leagues). A club
     from a country without league data is rated from its European cup results alone, when the calibration adopts it.
     `scripts/fit_and_backtest.py` validates both walk-forward and writes their hyper-parameters.
  3. Fixtures not yet finished in other competitions: the league standings the feed supplies (`MP, GF, GA`), which
     cannot contain this match yet. A FINISHED match never uses standings: they already include its own result.
  4. Otherwise the calibrated average home / away goals.

The ratings indexes are built from downloads that are refreshed at most every 12 hours, the old ones serving meanwhile;
`resolve` loads the one it needs itself (`warm` only saves the first fixture the wait). Tests and tools inject ready indexes with
`PreMatchPrior.with_indexes`, or `PreMatchPrior.offline()` for none at all.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Generic, TypeVar

import httpx

from app.engine.club_ratings import (
    ALL_DIVISIONS,
    CUP_FIRST_SEASON,
    EXTRA_LEAGUES,
    MAIN_DIVISIONS,
    OPENFOOTBALL_CUP_FILES,
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    CupFixture,
    SeasonFallbackConfig,
    football_data_url,
    is_cup,
    is_cup_only_team,
    openfootball_cup_url,
    parse_football_data_csv,
    parse_openfootball_cup_txt,
    resolve_cup_fixtures,
    season_walkforward_lambdas,
)
from app.engine.competitions import (
    by_statsbomb,
    club_division,
    is_club_rating_competition,
    is_major_finals_competition,
    is_national_team_competition,
)
from app.engine.fitted_params import get_fitted_params
from app.engine.international_ratings import (
    INTERNATIONAL_RESULTS_URL,
    HostSide,
    InternationalPriorConfig,
    InternationalRatingsIndex,
    parse_international_results_csv,
)
from app.engine.strength_model import compute_lambdas_from_season_stats
from app.engine.team_names import canonical_club_name, norm_key, strip_affixes
from app.schemas.match_schema import PreMatchPriorInfo, PriorSource, TeamSeasonStatsInput

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
ALIASES_PATH = _DATA_DIR / "club_name_aliases.json"
SB_CLUB_PRIORS_PATH = _DATA_DIR / "statsbomb_club_priors.json"

_REFRESH_SECONDS = 12 * 3600
_RETRY_AFTER_FAIL_SECONDS = 600
_MAX_PARALLEL_DOWNLOADS = 4


@dataclass(frozen=True)
class PriorEstimate:
    lambda_home: float
    lambda_away: float
    source: PriorSource
    results_through: date | None = None  # latest result before kick-off in the data this source used
    cup_results_through: date | None = None  # European cup fixtures: latest cup result before kick-off

    @property
    def lambdas(self) -> tuple[float, float]:
        return self.lambda_home, self.lambda_away

    def info(self) -> PreMatchPriorInfo:
        return PreMatchPriorInfo(
            source=self.source, results_through=self.results_through, cup_results_through=self.cup_results_through
        )


@dataclass(frozen=True)
class TeamRef:
    """A team as a feed names it: the display name, an optional second spelling, and the feed's own team id (the
    key of the feed's standings)."""

    name: str
    alt_name: str | None = None
    feed_id: str = ""


def fallback_lambdas(competition: str | None = None) -> tuple[float, float]:
    """Calibrated average (home, away) goals when no team-specific leak-free prior is available."""
    fp = get_fitted_params()
    prior = fp.international_prior if is_national_team_competition(competition) else fp.club_prior
    fb_h, fb_a = prior.fallback_lambdas
    return round(fb_h, 2), round(fb_a, 2)


T = TypeVar("T")


class RefreshingIndex(Generic[T]):
    """An index built by `loader`. After 12 h it is loaded again, the old one being used until the new one is ready; after
    a failed load the next attempt waits 10 minutes. One load serves every caller, and a caller that gives up (a poll past
    its deadline) does not stop it."""

    def __init__(self, loader: Callable[[], Awaitable[T]] | None, initial: T | None = None) -> None:
        self._loader = loader
        self._index = initial
        self._loaded_at = time.monotonic() if initial is not None else 0.0
        self._last_fail = -1e9
        self._loading: asyncio.Task[None] | None = None

    @classmethod
    def fixed(cls, index: T | None) -> RefreshingIndex[T]:
        return cls(None, index)

    @property
    def current(self) -> T | None:
        return self._index

    async def get(self) -> T | None:
        now = time.monotonic()
        fresh = self._index is not None and now - self._loaded_at < _REFRESH_SECONDS
        if self._loader is None or fresh or now - self._last_fail < _RETRY_AFTER_FAIL_SECONDS:
            return self._index
        if self._loading is None or self._loading.done():
            self._loading = asyncio.create_task(self._load(self._loader))
        if self._index is None:
            await asyncio.shield(self._loading)
        return self._index

    async def _load(self, loader: Callable[[], Awaitable[T]]) -> None:
        try:
            self._index = await loader()
            self._loaded_at = time.monotonic()
        except Exception as exc:
            self._last_fail = time.monotonic()
            logger.warning("ratings not loaded, trying again in %d minutes: %r", _RETRY_AFTER_FAIL_SECONDS // 60, exc)


# Rating math (an Elo pass, a GLM fit per new kickoff date) costs seconds of CPU. On the event loop it froze every
# request for minutes on a 0.1-CPU host, until the host's health check restarted the server. It runs on this thread
# instead, one call at a time: the indexes' caches are not thread-safe.
_RATINGS_THREAD = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ratings")


async def _rate(fn: Callable[[], T]) -> T:
    return await asyncio.get_running_loop().run_in_executor(_RATINGS_THREAD, fn)


class PreMatchPrior:
    def __init__(
        self,
        club: RefreshingIndex[ClubRatingsIndex],
        intl: RefreshingIndex[InternationalRatingsIndex],
        statsbomb_club_priors: Callable[[], Mapping[str, Sequence[float]]] | None = None,
    ) -> None:
        self.club = club
        self.intl = intl
        self._statsbomb_club_priors = statsbomb_club_priors or _load_statsbomb_club_priors

    @classmethod
    def default(cls) -> PreMatchPrior:
        """Ratings downloaded on first use and refreshed every 12 h."""
        return cls(RefreshingIndex(load_club_ratings_index), RefreshingIndex(load_international_ratings_index))

    @classmethod
    def with_indexes(
        cls,
        club: ClubRatingsIndex | None = None,
        intl: InternationalRatingsIndex | None = None,
        statsbomb_club_priors: Mapping[str, Sequence[float]] | None = None,
    ) -> PreMatchPrior:
        """Fixed in-memory indexes (None = that source is unavailable); nothing is downloaded."""
        sb = dict(statsbomb_club_priors or {})
        return cls(RefreshingIndex.fixed(club), RefreshingIndex.fixed(intl), lambda: sb)

    @classmethod
    def offline(cls) -> PreMatchPrior:
        return cls.with_indexes()

    async def warm(self, competitions: Iterable[str | None]) -> None:
        """Load the indexes these competitions need ahead of the first fixture."""
        slugs = list(competitions)
        if any(is_national_team_competition(s) for s in slugs):
            await self.intl.get()
        if any(is_club_rating_competition(s) for s in slugs):
            await self.club.get()

    def team_keys(self, competition: str | None, *names: str) -> frozenset[str]:
        """Keys two feeds' spellings of one team share ("Manchester United FC", "Man United"): the ratings data's
        team id of every spelling that resolves (in an index already loaded: this never downloads), and each
        spelling normalised without club affixes."""
        spellings = [n for n in names if n]
        keys = {f"name:{strip_affixes(norm_key(canonical_club_name(n))) or norm_key(n)}" for n in spellings}
        try:
            if is_national_team_competition(competition):
                intl = self.intl.current
                ids = [intl.resolve(n) for n in spellings] if intl is not None else []
            elif is_club_rating_competition(competition):
                club = self.club.current
                division = club_division(competition)
                country = ALL_DIVISIONS[division][0] if division in ALL_DIVISIONS else None
                ids = [club.resolve(n, country) for n in spellings] if club is not None else []
            else:
                ids = []
        except Exception:
            ids = []
        return frozenset(keys | {f"id:{i}" for i in ids if i})

    def fallback(self, competition: str | None = None) -> PriorEstimate:
        return PriorEstimate(*fallback_lambdas(competition), "fallback")

    async def resolve(
        self,
        competition: str | None,
        home: TeamRef | str,
        away: TeamRef | str,
        kickoff: date | datetime | str | None = None,
        *,
        neutral: bool | None = None,
        completed: bool = False,
        standings: Mapping[str, TeamSeasonStatsInput] | None = None,
    ) -> PriorEstimate:
        """The leak-free prior for one fixture.

        `kickoff`: the kick-off date (None = today; a finished match without one gets the fallback, since rating it
        as of today would include the match). `neutral`: the feed's neutral-site flag when it has one.
        `standings`: the feed's current standings keyed by its team id / lower-case names (unfinished matches only).
        """
        h = home if isinstance(home, TeamRef) else TeamRef(home)
        a = away if isinstance(away, TeamRef) else TeamRef(away)
        if completed and not kickoff:
            return self.fallback(competition)
        # every combination of the two teams' spellings: one may resolve only by its short name, the other only by
        # its full one ("Jagiellonia" v "Crystal Palace", where "Jagiellonia Bialystok" and "C Palace" do not)
        if is_national_team_competition(competition):
            intl = await self.intl.get()

            def _intl() -> PriorEstimate | None:
                for h_nm, a_nm in _name_pairs(h, a):
                    est = _international_prior(intl, h_nm, a_nm, kickoff, neutral, competition)
                    if est is not None:
                        return est
                return None

            found = await _rate(_intl)
            if found is not None:
                return found
        elif is_club_rating_competition(competition):
            club = await self.club.get()

            def _club() -> PriorEstimate | None:
                # the longer spelling first, since a short name can belong to another club ("Sparta" is Sparta
                # Rotterdam in the league data; "Sparta Prague" the Czech club of a European cup fixture)
                for h_nm, a_nm in _name_pairs(h, a, longest_first=True):
                    est = _club_prior(club, h_nm, a_nm, kickoff, neutral, competition)
                    if est is not None:
                        return est
                return None

            found = await _rate(_club)
            if found is not None:
                return found
        if not completed and standings:
            h_st = _standings_row(standings, h)
            a_st = _standings_row(standings, a)
            if h_st and a_st:
                res = compute_lambdas_from_season_stats(h_st, a_st)
                return PriorEstimate(res.lambda_home_pre, res.lambda_away_pre, "standings")
        return self.fallback(competition)

    async def resolve_statsbomb(
        self,
        statsbomb_match_id: int,
        competition_id: int,
        season_matches: Sequence[Mapping[str, Any]],
        home: str,
        away: str,
        match_date: str,
    ) -> PriorEstimate:
        """Leak-free prior for a StatsBomb match — never uses the match or anything after it:
          1. men's national teams: Elo x GLM over full-international results before kickoff;
          2. men's club matches covered by football-data.co.uk: the club Elo x GLM table precomputed by the fit;
          3. otherwise the in-competition walk-forward fallback over this competition-season's EARLIER fixtures.
        """
        comp = by_statsbomb(competition_id)
        if comp is not None and is_national_team_competition(comp.slug) and match_date:
            intl = await self.intl.get()
            est = await _rate(lambda: _international_prior(intl, home, away, match_date, None, comp.slug))
            if est is not None:
                return est
        hit = self._statsbomb_club_priors().get(str(int(statsbomb_match_id)))
        if hit:
            return PriorEstimate(round(float(hit[0]), 2), round(float(hit[1]), 2), "club_elo_glm")
        cfg = SeasonFallbackConfig.from_fitted(get_fitted_params().club_prior.season_fallback)
        kickoff = _iso_date(match_date)
        if kickoff is None:
            return PriorEstimate(round(cfg.global_home_goals, 2), round(cfg.global_away_goals, 2), "fallback")
        history = []
        for row in season_matches:
            d_row = _iso_date(row.get("match_date"))
            if d_row is None or row.get("home_score") is None or row.get("away_score") is None:
                continue
            history.append(
                (
                    d_row,
                    (row.get("home_team") or {}).get("home_team_name"),
                    (row.get("away_team") or {}).get("away_team_name"),
                    int(row["home_score"]),
                    int(row["away_score"]),
                )
            )
        lh, la = season_walkforward_lambdas(history, home, away, kickoff, cfg)
        through = max((row[0] for row in history if row[0] < kickoff), default=None)
        return PriorEstimate(round(lh, 2), round(la, 2), "season_history", through)


def _iso_date(raw: Any) -> date | None:
    try:
        return date.fromisoformat(str(raw or "")[:10])
    except ValueError:
        return None


def _standings_row(standings: Mapping[str, TeamSeasonStatsInput], team: TeamRef) -> TeamSeasonStatsInput | None:
    return (
        (standings.get(team.feed_id) if team.feed_id else None)
        or standings.get(team.name.lower())
        or standings.get(canonical_club_name(team.name).lower())
    )


def _international_prior(
    index: InternationalRatingsIndex | None,
    home: str,
    away: str,
    kickoff: date | datetime | str | None,
    neutral: bool | None,
    competition: str | None,
) -> PriorEstimate | None:
    """Venue: the results dataset's own record wins for already-played fixtures; otherwise the feed's neutral flag;
    otherwise major finals are treated as neutral and every other international as a true home match."""
    if index is None:
        return None
    try:
        on_date = kickoff if kickoff else datetime.now(UTC).date()
        cutoff, venue = index.fixture_context(home, away, on_date)
        major = is_major_finals_competition(competition)
        host: HostSide
        if venue != "unknown":
            host = venue  # type: ignore[assignment]
        elif neutral is True:
            host = None
        elif neutral is False:
            host = "home"
        else:
            host = None if major else "home"
        pair = index.predict_lambdas(home, away, cutoff, host=host, major=major)
        through = index.results_through(cutoff)
    except Exception:
        return None
    if pair is None:
        return None
    return PriorEstimate(round(pair[0], 2), round(pair[1], 2), "intl_elo_glm", through)


def _spellings(team: TeamRef, *, longest_first: bool = False) -> list[str]:
    """The team's distinct non-empty names, the display name first (or the longest first)."""
    names = list(dict.fromkeys(n for n in (team.name, team.alt_name) if n))
    return sorted(names, key=lambda n: -len(n.strip())) if longest_first else names


def _name_pairs(home: TeamRef, away: TeamRef, *, longest_first: bool = False) -> list[tuple[str, str]]:
    return [
        (h_nm, a_nm)
        for h_nm in _spellings(home, longest_first=longest_first)
        for a_nm in _spellings(away, longest_first=longest_first)
    ]


def _club_prior(
    index: ClubRatingsIndex | None,
    home: str,
    away: str,
    kickoff: date | datetime | str | None,
    neutral: bool | None,
    competition: str | None,
) -> PriorEstimate | None:
    """Domestic competitions pin the fixture to its division (and the clubs to that country); European cups use the
    cup's scoring bases and the league-strength offsets learned from earlier cup results (when the calibration
    enables them), treating the match as neutral only when the feed flags a neutral venue (finals). Source
    club_cup_only when a club is rated from its cup results alone."""
    if index is None:
        return None
    division = club_division(competition)
    country = ALL_DIVISIONS[division][0] if division in ALL_DIVISIONS else None
    try:
        on_date: Any = kickoff if kickoff else datetime.now(UTC).date()
        h_id, a_id = index.resolve(home, country), index.resolve(away, country)
        if h_id is None or a_id is None:
            return None
        pair = index.predict_ids(h_id, a_id, on_date, neutral=bool(neutral), division=division)
        through = index.results_through(on_date)
        cup_through = index.results_through(on_date, cups=True) if is_cup(division) else None
    except Exception:
        return None
    if pair is None:
        return None
    source: PriorSource = "club_cup_only" if is_cup_only_team(h_id) or is_cup_only_team(a_id) else "club_elo_glm"
    return PriorEstimate(round(pair[0], 2), round(pair[1], 2), source, through, cup_through)


# ---------------------------------------------------------------- default loaders


@lru_cache(maxsize=1)
def load_club_aliases() -> dict[str, str]:
    """Club-name aliases learned by the last `fit_and_backtest.py` run."""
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


def _season_start(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def _club_download_jobs(today: date, window_days: int) -> list[tuple[str, int | None]]:
    first = _season_start(today - timedelta(days=window_days + 30))
    last = _season_start(today)
    jobs: list[tuple[str, int | None]] = [(div, y) for div in MAIN_DIVISIONS for y in range(first, last + 1)]
    jobs += [(div, None) for div in EXTRA_LEAGUES]
    return jobs


async def _fetch_club_results(today: date, window_days: int) -> list[ClubResult]:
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
            rows = await asyncio.to_thread(parse_football_data_csv, text, div)  # ~50 files: keep the loop free
            return [r for r in rows if r.match_date >= cutoff]

        parts = await asyncio.gather(*(_one(d, y) for d, y in _club_download_jobs(today, window_days)))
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
            text = resp.content.decode("utf-8", errors="replace")
            return await asyncio.to_thread(parse_openfootball_cup_txt, text, comp, y)

        parts = await asyncio.gather(*(_one(y, c, comp) for y, c, comp in jobs))
    return [f for part in parts for f in part]


def build_club_ratings_index(results: list[ClubResult], cups: list[CupFixture] | None = None) -> ClubRatingsIndex:
    cfg = ClubPriorConfig.from_fitted(get_fitted_params().club_prior)
    aliases = load_club_aliases()
    cup_results: list[ClubResult] = []
    if cups and cfg.uses_cups:
        cup_results, _stats = resolve_cup_fixtures(
            ClubRatingsIndex(results, aliases=aliases), cups, cup_only_clubs=cfg.uses_cup_only
        )
    index = ClubRatingsIndex(results + cup_results, config=cfg, aliases=aliases)
    today = datetime.now(UTC).date()
    index.elo_before(today)  # warm the expensive caches off the event loop
    index.glm_before(today)
    index.shots_before(today)  # None unless the calibration adopted shot-based form
    return index


async def load_club_ratings_index() -> ClubRatingsIndex:
    """Download the football-data.co.uk league results covering the club GLM window (top two tiers of the main
    European leagues plus single-file leagues such as MLS / Liga MX / Brasileirão) and, when the calibration links
    leagues, the European cup results of the same seasons (openfootball/champions-league), then build the index with
    the fitted hyper-parameters (`calibrated_params.json -> club_prior`) and the learned club-name aliases.

    The same files carry shot counts (HS / AS / HST / AST) for the main European divisions; when the calibration
    adopts shot-based form, a second GLM on those counts feeds the prior wherever both clubs have them. Adopted
    short-term adjustments (last-5 form, promotion) are computed from the same index at prediction time."""
    cfg = ClubPriorConfig.from_fitted(get_fitted_params().club_prior)
    today = datetime.now(UTC).date()
    results = await _fetch_club_results(today, int(cfg.glm_window_days))
    if not results:
        raise RuntimeError("no club results downloaded")
    cups: list[CupFixture] = []
    if cfg.uses_cups:
        try:
            cups = await _fetch_cup_fixtures(today, int(cfg.glm_window_days))
        except Exception:
            cups = []  # cup data unavailable: leagues fall back to equal strength (δ = 0)
    return await asyncio.to_thread(build_club_ratings_index, results, cups)


def build_international_ratings_index(csv_text: str) -> InternationalRatingsIndex:
    cfg = InternationalPriorConfig.from_fitted(get_fitted_params().international_prior)
    index = InternationalRatingsIndex(parse_international_results_csv(csv_text), config=cfg)
    today = datetime.now(UTC).date()
    index.elo_before(today)  # warm the two expensive caches off the event loop
    index.glm_before(today)
    return index


async def load_international_ratings_index() -> InternationalRatingsIndex:
    """Download the CC0 full-international results CSV (~3.5 MB) and build the national-team index with the Elo->goals
    link and blend weight fitted by `scripts/fit_and_backtest.py` (`calibrated_params.json -> international_prior`)."""
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        resp = await client.get(INTERNATIONAL_RESULTS_URL)
        resp.raise_for_status()
        csv_text = resp.text
    return await asyncio.to_thread(build_international_ratings_index, csv_text)


_DEFAULT: PreMatchPrior | None = None


def prematch_prior() -> PreMatchPrior:
    """The process-wide prior (downloads on first use); pass your own `PreMatchPrior` to the feed functions instead
    when you need different indexes."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = PreMatchPrior.default()
    return _DEFAULT


def set_prematch_prior(prior: PreMatchPrior | None) -> None:
    """Install the process-wide prior (None: the downloading default, built on next use)."""
    global _DEFAULT
    _DEFAULT = prior

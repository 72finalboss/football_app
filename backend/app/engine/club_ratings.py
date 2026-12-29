"""Leak-Free Club Pre-Match Priors: Elo x Division-Aware Time-Decayed Poisson GLM over football-data.co.uk results.

Built ONLY from domestic league results played strictly before the kickoff date (football-data.co.uk: top two
tiers of the main European leagues since 1997/98, plus single-file leagues such as MLS, Liga MX, Brasileirão):

  1. Time-decayed L2 Poisson GLM with team attack / defence and per-division home & away scoring bases:
        log λ_H = bH[div] + att_H + def_A          log λ_A = bA[div] + att_A + def_H
     Division bases are unpenalised; promoted / relegated clubs tie the tiers of a country together, so a team's
     ratings stay on one scale when it changes division.
  2. Elo with a goal-difference multiplier g(margin)^p (eloratings.net g; p fitted, 0 = margin ignored) and home
     advantage; a club entering the data starts at its division's current mean rating. Mapped to goals around the same division bases:
        log λ_H = bH[div] + c1·Δ + c2·Δ²           log λ_A = bA[div] − c1·Δ + c2·Δ²       Δ = (Elo_H − Elo_A) / 400
  3. Log-linear blend:  log λ = w·log λ_GLM + (1 − w)·log λ_Elo
  4. Shot-based form (when `shot_stat` is set, both clubs play in the same country's league system and both have
     shot counts in the window): a second time-decayed
     L2 Poisson GLM of the same shape on shots on target (or all shots), whose ratings are mapped to the goal scale
     by a fitted link s. Shot counts are a far less noisy measure of how well a team plays than goals, so they carry
     form the goals GLM only sees slowly. With shot ratings available the blend becomes
        log λ_H = bH + w_g·(att_H + def_A) + w_s·s·(satt_H + sdef_A) + w_e·(c1·Δ + c2·Δ²)
     (w_g + w_s + w_e = 1); otherwise it is exactly step 3. Shot ratings only compare a club with its own league:
     a club that out-shoots a weak league looks too strong against foreign opposition (European cup log-loss got
     worse with them on both the cup validation and test seasons), so cross-country fixtures keep the goals-only blend.
  5. Short-term adjustments (same-country fixtures, groups adopted by validation): log λ += β·x with
        form       goals for / against over each club's last `form_matches` league matches minus its division mean
        promotion  decay-weighted share of the club's window matches played in another tier (tier − current tier):
                   ≈ +1 for a newly promoted club, fading as it plays in its new division
     (Rest days were tested too and dropped: they improved 2010-15 validation log-loss by only 0.00001.)
     Each group has an own-side and an opponent-side coefficient, fitted by Poisson regression with the prior above as
     offset on the validation seasons (no intercept: x = 0 leaves the prior unchanged).

Hyper-parameters are chosen by walk-forward validation on seasons that END before the 2015/16 training seasons of
`scripts/fit_and_backtest.py`; 2016/17 onwards is kept as an untouched test period.

Cross-country fixtures: domestic results alone cannot tell leagues apart, so European cup results
(openfootball/champions-league: UCL / UEL / UECL, 90' scores) link the national ladders when enabled:
  * Elo: cup matches move rating points between clubs of different countries (K = `elo_cup_k`);
  * GLM: one strength offset δ per country, identified only by cup matches (L2 `glm_country_tau`):
        cup match   log λ_H = bH[cup] + att_H + def_A + δ[c_H] − δ[c_A]      (δ cancels in domestic matches)
With `elo_cup_k = 0` and `glm_country_tau = inf` cup results are ignored and leagues are compared as equally strong.
Countries with no cup data (e.g. Club World Cup opponents from other continents) keep δ = 0.
Clubs that enter UEFA competitions for one country but play in another's league (Monaco, Welsh clubs in the English
pyramid, Vaduz) are looked up in the league they play in (`CUP_HOST_LEAGUE`).

Cup-only clubs (`cup_only_clubs`): a club from a country without league data (Czechia, Croatia, Israel, ...) is rated
from its European cup results alone, in a second fit that leaves every league club's rating as it is:
    cup match   log λ_H = bH[cup] + A_H + D_A + (Δ_H − Δ_A)       log λ_A = bA[cup] + A_A + D_H − (Δ_H − Δ_A)
A league club's (A, D, Δ) are its (att, def, δ[country]) from the fit above at the same cutoff, the cup bases too; a
cup-only club's are (att_u, def_u, μ + ε[country]), with L2 `cup_only_l2_tau` on att_u / def_u, L2
`cup_only_country_tau` on ε and μ free: a club with few cup matches is rated like its country's other entrants, a
country with few matches like the average entrant from a country without league data. Fixtures with a cup-only club use
this fit alone (no Elo, shots or short-term adjustments: none exists for these clubs).
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, NamedTuple

import numpy as np
from scipy.optimize import minimize

from app.engine.fitted_params import (
    ClubAdjustmentsFit,
    ClubCupOnlyFit,
    ClubPriorFit,
    ClubShotsFit,
    SeasonFallbackFit,
)
from app.engine.international_ratings import _to_date, elo_margin_multiplier
from app.engine.team_names import canonical_club_name, club_name_tokens, cup_only_club_key, norm_key, strip_affixes

FOOTBALL_DATA_BASE = "https://www.football-data.co.uk"

# football-data.co.uk division code -> (country code, tier). One CSV per season: /mmz4281/{yyYY}/{code}.csv
MAIN_DIVISIONS: dict[str, tuple[str, int]] = {
    "E0": ("ENG", 1),
    "E1": ("ENG", 2),
    "E2": ("ENG", 3),
    "SC0": ("SCO", 1),
    "SC1": ("SCO", 2),
    "D1": ("GER", 1),
    "D2": ("GER", 2),
    "I1": ("ITA", 1),
    "I2": ("ITA", 2),
    "SP1": ("ESP", 1),
    "SP2": ("ESP", 2),
    "F1": ("FRA", 1),
    "F2": ("FRA", 2),
    "N1": ("NED", 1),
    "B1": ("BEL", 1),
    "P1": ("POR", 1),
    "T1": ("TUR", 1),
    "G1": ("GRE", 1),
}
# Single-file leagues (all seasons since 2012 in /new/{code}.csv) -> (country code, tier)
EXTRA_LEAGUES: dict[str, tuple[str, int]] = {
    "USA": ("USA", 1),
    "MEX": ("MEX", 1),
    "BRA": ("BRA", 1),
    "ARG": ("ARG", 1),
    "JPN": ("JPN", 1),
    "AUT": ("AUT", 1),
    "DNK": ("DEN", 1),
    "SWZ": ("SUI", 1),
    "NOR": ("NOR", 1),
    "SWE": ("SWE", 1),
    "POL": ("POL", 1),
}
ALL_DIVISIONS: dict[str, tuple[str, int]] = {**MAIN_DIVISIONS, **EXTRA_LEAGUES}
COVERED_COUNTRIES = frozenset(c for c, _ in ALL_DIVISIONS.values())

# European club competitions (openfootball/champions-league Football.TXT files, CC0) used to link the leagues
CUP_COMPETITIONS: dict[str, str] = {
    "UCL": "UEFA Champions League",
    "UEL": "UEFA Europa League",
    "UECL": "UEFA Conference League",
}
OPENFOOTBALL_CUPS_BASE = "https://raw.githubusercontent.com/openfootball/champions-league/master"
OPENFOOTBALL_CUP_FILES: dict[str, str] = {"cl": "UCL", "clq": "UCL", "el": "UEL", "elq": "UEL", "conf": "UECL", "confq": "UECL"}
CUP_FIRST_SEASON = 2011
# openfootball country code -> the covered country whose league the club plays in (Monaco in Ligue 1, Swansea / Cardiff
# in the English pyramid, Vaduz in the Swiss league); a club of that code not found there is a cup-only club
CUP_HOST_LEAGUE: dict[str, str] = {"MCO": "FRA", "WAL": "ENG", "LIE": "SUI"}


def cup_only_team_id(country: str, name: str) -> str:
    """Team id of a club rated from European cup results only: country code / `cup_only_club_key`."""
    return f"{country}/{cup_only_club_key(name)}"


def is_cup_only_team(team: str) -> bool:
    return team.split("/", 1)[0] not in COVERED_COUNTRIES


def is_cup(division: str | None) -> bool:
    return division in CUP_COMPETITIONS


MIN_MATCHES_IN_WINDOW = 3

def season_code(start_year: int) -> str:
    """football-data.co.uk season folder, e.g. 2015 -> '1516'."""
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def football_data_url(division: str, start_year: int | None = None) -> str:
    if division in EXTRA_LEAGUES:
        return f"{FOOTBALL_DATA_BASE}/new/{division}.csv"
    if start_year is None:
        raise ValueError("main-division files are per season")
    return f"{FOOTBALL_DATA_BASE}/mmz4281/{season_code(start_year)}/{division}.csv"


# The Greek files of 2000/01 to 2004/05 spell four clubs differently from the other seasons; read as they are, each
# would be a new club without its earlier results
RESPELLED_CLUBS: dict[tuple[str, str], str] = {
    ("G1", "Eth Asteras"): "Ethnikos Asteras",
    ("G1", "Kalithea"): "Kallithea",
    ("G1", "Proodeftiki"): "Proodeytiki",
    ("G1", "Yiannina"): "Giannina",
}


def _parse_fd_date(raw: str) -> date | None:
    s = (raw or "").strip()
    try:
        dd, mm, yy = s.split("/")
        y = int(yy)
        if y < 100:
            y += 1900 if y >= 90 else 2000
        return date(y, int(mm), int(dd))
    except (ValueError, TypeError):
        return None


def team_id(division: str, name: str) -> str:
    """Country-namespaced team id ('ENG/Man United'): football-data names are only unique within a country."""
    name = name.strip()
    return f"{ALL_DIVISIONS[division][0]}/{RESPELLED_CLUBS.get((division, name), name)}"


@dataclass(frozen=True)
class ClubResult:
    match_date: date
    home: str  # team id
    away: str  # team id
    home_score: int
    away_score: int
    division: str
    neutral: bool = False
    home_shots: int | None = None  # all shots (football-data.co.uk HS / AS); None where not recorded
    away_shots: int | None = None
    home_sot: int | None = None  # shots on target (HST / AST)
    away_sot: int | None = None

    def shot_pair(self, stat: str) -> tuple[int, int] | None:
        """(home, away) counts of `stat` ('sot' or 'shots'), or None when either is missing."""
        h, a = (self.home_sot, self.away_sot) if stat == "sot" else (self.home_shots, self.away_shots)
        return None if h is None or a is None else (h, a)


def _opt_count(raw: str | None) -> int | None:
    """Non-negative integer count from a CSV cell, None when blank or malformed."""
    try:
        v = int(float(raw or ""))
    except ValueError:
        return None
    return v if v >= 0 else None


class FootballDataRow(NamedTuple):
    """One line of a football-data.co.uk CSV: the raw cells, and either the match read from them or why there is none."""

    line: int  # 1-based line in the file (the header is line 1)
    cells: dict[str, str]
    match_date: date | None
    home: str
    away: str
    result: ClubResult | None
    dropped: str | None  # "blank", "no_teams" (a dated line without team names), "bad_date" or "no_score" (unplayed)
    on_target_dropped: bool  # more shots on target than shots: those counts are left out of `result`


def read_football_data_csv(text: str, division: str) -> Iterator[FootballDataRow]:
    """Every line of one football-data.co.uk CSV (per-season main format or single-file 'new' leagues format).

    The only reader of these files: the app, the model comparison and the data checks all go through it, so a row is
    kept, dropped or corrected the same way everywhere."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    for r in reader:
        # HT / AT: the Greek files of 2000/01 to 2004/05
        home = (r.get("HomeTeam") or r.get("Home") or r.get("HT") or "").strip()
        away = (r.get("AwayTeam") or r.get("Away") or r.get("AT") or "").strip()
        hs_raw = r.get("FTHG") if r.get("FTHG") not in (None, "") else r.get("HG")
        as_raw = r.get("FTAG") if r.get("FTAG") not in (None, "") else r.get("AG")
        d = _parse_fd_date(r.get("Date") or "")
        if not home or not away or d is None:
            why = "no_teams" if d is not None else "bad_date" if home and away else "blank"
            yield FootballDataRow(reader.line_num, r, d, home, away, None, why, False)
            continue
        try:
            hs, as_ = int(float(hs_raw or "")), int(float(as_raw or ""))
        except ValueError:
            yield FootballDataRow(reader.line_num, r, d, home, away, None, "no_score", False)
            continue
        sh, sa = _opt_count(r.get("HS")), _opt_count(r.get("AS"))
        th, ta = _opt_count(r.get("HST")), _opt_count(r.get("AST"))
        inconsistent = sh is not None and sa is not None and th is not None and ta is not None and (th > sh or ta > sa)
        if inconsistent:
            th = ta = None
        result = ClubResult(
            d, team_id(division, home), team_id(division, away), hs, as_, division,
            home_shots=sh, away_shots=sa, home_sot=th, away_sot=ta,
        )
        yield FootballDataRow(reader.line_num, r, d, home, away, result, None, inconsistent)


def parse_football_data_csv(text: str, division: str) -> list[ClubResult]:
    """The matches of one football-data.co.uk CSV."""
    return [row.result for row in read_football_data_csv(text, division) if row.result is not None]


# ----------------------------------------------------------------------------------------------- European cups


@dataclass(frozen=True)
class CupFixture:
    """One European cup match from an openfootball Football.TXT file (names not yet resolved to team ids)."""

    match_date: date
    home_name: str
    home_country: str
    away_name: str
    away_country: str
    home_score: int  # after 90 minutes
    away_score: int
    competition: str
    neutral: bool


def openfootball_cup_url(start_year: int, file_code: str) -> str:
    return f"{OPENFOOTBALL_CUPS_BASE}/{start_year}-{(start_year + 1) % 100:02d}/{file_code}.txt"


_MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
_CUP_DATE_RE = re.compile(
    r"^\s*\[?(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\.?\s+(?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})(?:\s+(?P<year>\d{4}))?\]?\s*$"
)
_CUP_MATCH_RE = re.compile(
    r"^\s*(?:\d{1,2}[:.]\d{2}\s+)?(?P<h>.+?) \((?P<hc>[A-Z]{3})\)\s+v\s+(?P<a>.+?) \((?P<ac>[A-Z]{3})\)\s+(?P<sc>.+?)\s*$"
)
_SCORE_FT_RE = re.compile(r"^(\d+)-(\d+)(?:\s+\((\d+)-(\d+)\))?$")
_SCORE_AET_RE = re.compile(r"^(?:\d+-\d+\s+pen\.\s+)?(\d+)-(\d+)\s+a\.e\.t\.\s+\((\d+)-(\d+)(?:,\s*(\d+)-(\d+))?\)$")
_FINAL_STAGE_RE = re.compile(r"(^|,\s*)Final$")


def _cup_score_90(score: str) -> tuple[int, int] | None:
    """90-minute score from a Football.TXT score field; None for awarded / cancelled / unprovable results.

    'FT (HT)' -> FT;  'AET a.e.t. (FT, HT)' -> FT;  'AET a.e.t. (X)' -> X only if X == AET (otherwise X may be HT).
    """
    m = _SCORE_FT_RE.match(score)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _SCORE_AET_RE.match(score)
    if m:
        aet = (int(m.group(1)), int(m.group(2)))
        first = (int(m.group(3)), int(m.group(4)))
        if m.group(5) is not None or first == aet:
            return first
    return None


def parse_openfootball_cup_txt(text: str, competition: str, season_start_year: int) -> list[CupFixture]:
    """Parse one openfootball/champions-league Football.TXT file.

    Date lines without a year continue the last one (rolling over December -> January); matches under a 'Final'
    stage are at a neutral venue. Every team carries a 3-letter country code, e.g. 'Arsenal FC (ENG)'.
    """
    out: list[CupFixture] = []
    ref = date(season_start_year, 7, 1)  # dates without a year take the year that puts them closest to the last date
    current: date | None = None
    neutral = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] in "#=":
            continue
        if stripped.startswith("\u25aa"):
            neutral = bool(_FINAL_STAGE_RE.search(stripped.lstrip("\u25aa").strip()))
            continue
        dm = _CUP_DATE_RE.match(line)
        if dm:
            month = _MONTHS.get(dm.group("mon"))
            if month is None:
                continue
            years = [int(dm.group("year"))] if dm.group("year") else [ref.year - 1, ref.year, ref.year + 1]
            cands = []
            for y in years:
                try:
                    cands.append(date(y, month, int(dm.group("day"))))
                except ValueError:
                    continue
            current = min(cands, key=lambda d: abs((d - ref).days)) if cands else None
            # a season file never leaves [June of the start year, July of the next]: anything else is a parse error
            if current is not None and not (date(season_start_year, 6, 1) <= current <= date(season_start_year + 1, 7, 31)):
                current = None
            if current is not None:
                ref = current
            continue
        mm = _CUP_MATCH_RE.match(line)
        if mm is None or current is None:
            continue
        score = _cup_score_90(mm.group("sc").strip())
        if score is None:
            continue
        out.append(
            CupFixture(
                current, mm.group("h").strip(), mm.group("hc"), mm.group("a").strip(), mm.group("ac"),
                score[0], score[1], competition, neutral,
            )
        )
    return out


class _TopFlightNameMatcher:
    """Last-resort resolver for cup names: within the club's country, the UNIQUE club that played the top division in
    the cup season or the one before and whose name words are a subset (or superset) of the cup name's words."""

    def __init__(self, index: ClubRatingsIndex) -> None:
        top = {div for div, (_c, tier) in ALL_DIVISIONS.items() if tier == 1}
        self.seasons: dict[str, set[int]] = defaultdict(set)
        for r in index.results:
            if r.division in top:
                sk = r.match_date.year if r.match_date.month >= 7 else r.match_date.year - 1
                self.seasons[r.home].add(sk)
                self.seasons[r.away].add(sk)
        self.tokens = {t: club_name_tokens(t.split("/", 1)[1]) for t in self.seasons}

    def resolve(self, name: str, country: str, on: date) -> str | None:
        toks = club_name_tokens(name)
        if not toks:
            return None
        sk = on.year if on.month >= 7 else on.year - 1
        hits = [
            t
            for t, ft in self.tokens.items()
            if t.startswith(country + "/") and ft and (ft <= toks or toks <= ft) and self.seasons[t] & {sk, sk - 1}
        ]
        return hits[0] if len(hits) == 1 else None


def resolve_cup_fixtures(
    index: ClubRatingsIndex, fixtures: Iterable[CupFixture], *, cup_only_clubs: bool = False
) -> tuple[list[ClubResult], dict[str, Any]]:
    """Map cup fixtures to team ids (name + country code): learned aliases / exact names first, then the unique
    top-flight club of that country whose name words match. A club whose code has a host league (`CUP_HOST_LEAGUE`) is
    looked up there. A club from a country without league data gets a cup-only team id (`cup_only_team_id`) when
    `cup_only_clubs` is set; otherwise its fixtures are dropped and counted, as are fixtures with a club of a covered
    country that cannot be resolved unambiguously.

    stats: resolved (both clubs in the league data), cup_only (at least one cup-only club, kept), uncovered_country
    (dropped: a club from a country without league data), unresolved_name (dropped), host_league (resolved through a
    host league)."""
    out: list[ClubResult] = []
    stats: dict[str, Any] = {
        "total": 0, "resolved": 0, "cup_only": 0, "uncovered_country": 0, "unresolved_name": 0, "host_league": 0,
    }
    missing: Counter[str] = Counter()
    token_matches: dict[str, str] = {}
    matcher = _TopFlightNameMatcher(index)

    def _resolve(name: str, country: str, on: date) -> str | None:
        hit = index.resolve(name, country)
        if hit is None:
            hit = matcher.resolve(name, country, on)
            if hit is not None:
                token_matches[f"{name} ({country})"] = hit
        return hit

    def _side(name: str, country: str, on: date) -> tuple[str | None, str]:
        """(team id, how): 'league' / 'host' (a club in the league data), 'cup_only', 'uncovered' or 'unresolved'."""
        host = CUP_HOST_LEAGUE.get(country)
        if country in COVERED_COUNTRIES or host is not None:
            hit = _resolve(name, host or country, on)
            if hit is not None:
                return hit, "host" if host else "league"
            if host is None:
                return None, "unresolved"
        return (cup_only_team_id(country, name), "cup_only") if cup_only_clubs else (None, "uncovered")

    for f in fixtures:
        stats["total"] += 1
        h, how_h = _side(f.home_name, f.home_country, f.match_date)
        a, how_a = _side(f.away_name, f.away_country, f.match_date)
        hows = {how_h, how_a}
        if "unresolved" in hows or (h is not None and h == a):
            stats["unresolved_name"] += 1
            for nm, cc, how in ((f.home_name, f.home_country, how_h), (f.away_name, f.away_country, how_a)):
                if how == "unresolved":
                    missing[f"{nm} ({cc})"] += 1
            continue
        if "uncovered" in hows or h is None or a is None:
            stats["uncovered_country"] += 1
            continue
        stats["cup_only" if "cup_only" in hows else "resolved"] += 1
        stats["host_league"] += "host" in hows
        out.append(ClubResult(f.match_date, h, a, f.home_score, f.away_score, f.competition, f.neutral))
    stats["top_unresolved"] = dict(missing.most_common(25))
    stats["name_word_matches"] = dict(sorted(token_matches.items()))
    return out, stats


ADJUST_GROUPS = ("form", "promotion")  # coefficient pairs (own side, opponent side) are stored in this order


def shot_threshold(config: ClubPriorConfig) -> int:
    """Shot-recorded matches both clubs need in the window for the shot blend: the rating threshold, and never
    fewer than one (no shot data, no shot rating)."""
    return max(1, config.min_matches)


class ClubInputs(NamedTuple):
    """A club's short-term state before kick-off (floats, or numpy arrays when vectorised over fixtures)."""

    gf_dev: Any  # mean goals scored over its last `form_matches` league matches − its division's mean goals per team
    ga_dev: Any  # mean goals conceded over the same matches − the same division mean
    tier_gap: Any  # decay-weighted mean (tier of its window league matches − current tier); 0 without other tiers


def adjustment_terms(config: ClubPriorConfig, home: ClubInputs, away: ClubInputs) -> tuple[Any, Any]:
    """(Δ log λ_H, Δ log λ_A) of the adopted short-term adjustment groups (zeros when none are adopted)."""
    adj_h: Any = 0.0
    adj_a: Any = 0.0
    coefs = iter(config.adjust_coefs)
    for group in ADJUST_GROUPS:
        if group not in config.adjust_groups:
            continue
        own, opp = next(coefs), next(coefs)
        if group == "form":  # a side's goals: its own scoring form and the opponent's conceding form
            adj_h = adj_h + own * home.gf_dev + opp * away.ga_dev
            adj_a = adj_a + own * away.gf_dev + opp * home.ga_dev
        else:  # promotion
            adj_h = adj_h + own * home.tier_gap + opp * away.tier_gap
            adj_a = adj_a + own * away.tier_gap + opp * home.tier_gap
    return adj_h, adj_a


@dataclass(frozen=True)
class ClubPriorConfig:
    glm_half_life_days: float = 365.0
    glm_l2_tau: float = 2.0
    glm_window_days: int = 1095
    glm_refit_step_days: int = 1
    elo_k: float = 20.0
    elo_home_advantage: float = 70.0
    elo_lambda_coefs: tuple[float, ...] = (0.75, 0.0)
    blend_w_glm: float = 0.7
    elo_cup_k: float = 0.0  # 0: European cup results never touch Elo
    glm_country_tau: float = math.inf  # inf: no country offsets (leagues treated as equally strong)
    shot_stat: str = ""  # "": goals-only prior; "sot": shots on target; "shots": all shots
    shot_half_life_days: float = 365.0
    shot_l2_tau: float = 4.0
    shot_link: float = 1.0  # log shot-rate rating -> log goal-rate scale
    blend_with_shots: tuple[float, float, float] = (1.0, 0.0, 0.0)  # (w_goals_glm, w_shots_glm, w_elo)
    adjust_groups: tuple[str, ...] = ()  # adopted subset of ADJUST_GROUPS (empty: no short-term adjustment)
    adjust_coefs: tuple[float, ...] = ()  # (own, opponent) per adopted group, in ADJUST_GROUPS order
    form_matches: int = 5
    elo_margin_power: float = 1.0  # p: 0 = goal margin ignored, 1 = eloratings.net multiplier
    min_matches: int = MIN_MATCHES_IN_WINDOW  # fewer league matches in the window -> not rated (the app falls back)
    cup_only_clubs: bool = False  # rate clubs from countries without league data from their cup results
    cup_only_l2_tau: float = 4.0  # L2 on a cup-only club's attack / defence
    cup_only_country_tau: float = 2.0  # L2 on a country's offset from the mean of countries without league data

    @property
    def uses_cups(self) -> bool:
        return self.elo_cup_k > 0.0 or math.isfinite(self.glm_country_tau)

    @property
    def uses_cup_only(self) -> bool:
        """Cup-only ratings sit on the cup bases and country offsets of the league fit, so they need both."""
        return self.cup_only_clubs and math.isfinite(self.glm_country_tau)

    @property
    def uses_shots(self) -> bool:
        return self.shot_stat in ("sot", "shots")

    @property
    def uses_adjustments(self) -> bool:
        return bool(self.adjust_groups)

    @classmethod
    def from_fitted(cls, prior: ClubPriorFit) -> ClubPriorConfig:
        """The app's club prior settings from the fitted `club_prior` block (settings an older fit lacks keep the
        defaults above)."""
        glm, elo = prior.glm, prior.elo
        base = cls()
        return cls(
            glm_half_life_days=glm.half_life_days,
            glm_l2_tau=glm.l2_tau,
            glm_window_days=glm.window_days,
            elo_k=elo.k,
            elo_home_advantage=elo.home_advantage,
            elo_lambda_coefs=elo.lambda_coefs,
            blend_w_glm=prior.blend_w_glm,
            elo_cup_k=elo.cup_k,
            elo_margin_power=base.elo_margin_power if elo.margin_power is None else elo.margin_power,
            min_matches=base.min_matches if prior.min_matches is None else prior.min_matches,
            glm_country_tau=base.glm_country_tau if glm.country_tau is None else glm.country_tau,
            **cls._shot_fields(prior.shots),
            **cls._adjust_fields(prior.adjustments),
            **cls._cup_only_fields(prior.cup_only),
        )

    @staticmethod
    def _cup_only_fields(cup_only: ClubCupOnlyFit | None) -> dict[str, Any]:
        if cup_only is None or not cup_only.adopted:
            return {}
        return {
            "cup_only_clubs": True,
            "cup_only_l2_tau": cup_only.l2_tau,
            "cup_only_country_tau": cup_only.country_tau,
        }

    @staticmethod
    def _adjust_fields(adj: ClubAdjustmentsFit) -> dict[str, Any]:
        groups = tuple(g for g in ADJUST_GROUPS if g in adj.coefs)
        if not groups:
            return {}
        return {
            "adjust_groups": groups,
            "adjust_coefs": tuple(c for g in groups for c in adj.coefs[g]),
            "form_matches": adj.form_matches,
        }

    @staticmethod
    def _shot_fields(shots: ClubShotsFit) -> dict[str, Any]:
        if shots.stat is None:
            return {}
        return {
            "shot_stat": shots.stat,
            "shot_half_life_days": shots.half_life_days,
            "shot_l2_tau": shots.l2_tau,
            "shot_link": shots.link,
            "blend_with_shots": shots.blend,
        }


def _fit_team_glm(
    hi: np.ndarray,
    ai: np.ndarray,
    di: np.ndarray,
    yh: np.ndarray,
    ya: np.ndarray,
    w: np.ndarray,
    n_t: int,
    n_d: int,
    tau: float,
    theta0: np.ndarray,
    *,
    cup_pos: np.ndarray | None = None,
    ch: np.ndarray | None = None,
    ca: np.ndarray | None = None,
    n_c: int = 0,
    tau_c: float = 0.0,
    clip: tuple[float, float] = (-5.0, 3.0),
) -> np.ndarray:
    """Weighted L2 Poisson GLM  log E[y_H] = bH[div] + att_H + def_A,  log E[y_A] = bA[div] + att_A + def_H
    (+ country offsets on cup rows when n_c > 0). θ = [att (n_t), def (n_t), bH (n_d), bA (n_d), δ (n_c)].
    `clip` only guards exp() against overflow far outside the data's range (goals: e^3 ≈ 20 a match)."""
    o_bh, o_ba, o_c = 2 * n_t, 2 * n_t + n_d, 2 * n_t + 2 * n_d
    lo, hi_clip = clip

    def _loss(th: np.ndarray) -> tuple[float, np.ndarray]:
        att, dfn = th[:n_t], th[n_t : 2 * n_t]
        bh, ba = th[o_bh : o_bh + n_d], th[o_ba : o_ba + n_d]
        eh = bh[di] + att[hi] + dfn[ai]
        ea = ba[di] + att[ai] + dfn[hi]
        if n_c:
            assert cup_pos is not None and ch is not None and ca is not None
            delta = th[o_c : o_c + n_c]
            gap = delta[ch] - delta[ca]
            eh[cup_pos] += gap
            ea[cup_pos] -= gap
        eh = np.clip(eh, lo, hi_clip)
        ea = np.clip(ea, lo, hi_clip)
        lh, la = np.exp(eh), np.exp(ea)
        loss = float(np.sum(w * (lh - yh * eh + la - ya * ea))) + 0.5 * tau * float(att @ att + dfn @ dfn)
        rh, ra = w * (lh - yh), w * (la - ya)
        g = np.empty_like(th)
        g[:n_t] = np.bincount(hi, rh, n_t) + np.bincount(ai, ra, n_t) + tau * att
        g[n_t : 2 * n_t] = np.bincount(ai, rh, n_t) + np.bincount(hi, ra, n_t) + tau * dfn
        g[o_bh : o_bh + n_d] = np.bincount(di, rh, n_d)
        g[o_ba : o_ba + n_d] = np.bincount(di, ra, n_d)
        if n_c:
            assert cup_pos is not None and ch is not None and ca is not None
            diff = rh[cup_pos] - ra[cup_pos]
            loss += 0.5 * tau_c * float(delta @ delta)
            g[o_c : o_c + n_c] = np.bincount(ch, diff, n_c) - np.bincount(ca, diff, n_c) + tau_c * delta
        return loss, g

    return np.asarray(
        minimize(_loss, theta0, jac=True, method="L-BFGS-B", options={"maxiter": 4000, "ftol": 1e-12, "gtol": 1e-8}).x
    )


@dataclass(frozen=True)
class ClubGLM:
    att: np.ndarray
    dfn: np.ndarray
    base_h: np.ndarray  # per division
    base_a: np.ndarray
    theta: np.ndarray
    n_in_window: np.ndarray
    fitted_through: int  # ordinal of the snapped cutoff actually used
    country_delta: np.ndarray  # per country (zeros when cup results are not used)
    uses_cups: bool = False


@dataclass(frozen=True)
class CupOnlyFit:
    """Ratings of the cup-only clubs at one cutoff (arrays in `ClubRatingsIndex.cup_only_teams` order)."""

    att: np.ndarray
    dfn: np.ndarray
    strength: np.ndarray  # μ + ε[country] of each club
    country_eps: np.ndarray  # ε per country in `ClubRatingsIndex.cup_only_countries` order
    mean: float  # μ
    theta: np.ndarray
    n_in_window: np.ndarray  # cup matches per cup-only club in the window
    fitted_cups: frozenset[int]  # division indices whose cup bases the league fit estimated (league-club matches)


def _fit_cup_only_glm(
    yh: np.ndarray,
    ya: np.ndarray,
    w: np.ndarray,
    fixed_h: np.ndarray,
    fixed_a: np.ndarray,
    uh: np.ndarray,
    ua: np.ndarray,
    ch: np.ndarray,
    ca: np.ndarray,
    n_u: int,
    n_c: int,
    tau: float,
    tau_c: float,
    theta0: np.ndarray,
) -> np.ndarray:
    """Weighted L2 Poisson fit of cup-only clubs on cup rows (see the module docstring). `fixed_h` / `fixed_a`: the
    known part of each row's log rate (cup base and the league club's terms); `uh` / `ua`: cup-only club of each side
    (-1: a league club); `ch` / `ca`: that club's country. θ = [att (n_u), def (n_u), ε (n_c), μ]."""
    o_e, o_m = 2 * n_u, 2 * n_u + n_c
    h_on, a_on = uh >= 0, ua >= 0
    sgn = h_on.astype(np.float64) - a_on.astype(np.float64)  # μ enters the gap Δ_H − Δ_A once per cup-only side
    uh_c, ua_c, ch_c, ca_c = np.maximum(uh, 0), np.maximum(ua, 0), np.maximum(ch, 0), np.maximum(ca, 0)

    def _loss(th: np.ndarray) -> tuple[float, np.ndarray]:
        att, dfn, eps, mu = th[:n_u], th[n_u:o_e], th[o_e:o_m], th[o_m]
        str_h = np.where(h_on, eps[ch_c], 0.0)
        str_a = np.where(a_on, eps[ca_c], 0.0)
        gap = str_h - str_a + mu * sgn
        eh = fixed_h + np.where(h_on, att[uh_c], 0.0) + np.where(a_on, dfn[ua_c], 0.0) + gap
        ea = fixed_a + np.where(a_on, att[ua_c], 0.0) + np.where(h_on, dfn[uh_c], 0.0) - gap
        eh = np.clip(eh, -5.0, 3.0)
        ea = np.clip(ea, -5.0, 3.0)
        lh, la = np.exp(eh), np.exp(ea)
        loss = float(np.sum(w * (lh - yh * eh + la - ya * ea)))
        loss += 0.5 * tau * float(att @ att + dfn @ dfn) + 0.5 * tau_c * float(eps @ eps)
        rh, ra = w * (lh - yh), w * (la - ya)
        diff = rh - ra
        g = np.empty_like(th)
        g[:n_u] = np.bincount(uh[h_on], rh[h_on], n_u) + np.bincount(ua[a_on], ra[a_on], n_u) + tau * att
        g[n_u:o_e] = np.bincount(uh[h_on], ra[h_on], n_u) + np.bincount(ua[a_on], rh[a_on], n_u) + tau * dfn
        g[o_e:o_m] = np.bincount(ch[h_on], diff[h_on], n_c) - np.bincount(ca[a_on], diff[a_on], n_c) + tau_c * eps
        g[o_m] = float(np.sum(diff * sgn))
        return loss, g

    return np.asarray(
        minimize(_loss, theta0, jac=True, method="L-BFGS-B", options={"maxiter": 4000, "ftol": 1e-12, "gtol": 1e-8}).x
    )


@dataclass
class ClubRatingsIndex:
    """Indexed club results with as-of-date Elo snapshots, GLM fits and pre-match λ predictions."""

    results: Sequence[ClubResult]
    config: ClubPriorConfig = field(default_factory=ClubPriorConfig)
    aliases: dict[str, str] = field(default_factory=dict)
    cache_size: int = 64

    def __post_init__(self) -> None:
        # Drop exact duplicates (a fixture listed twice would double its weight). Cup results are kept only when the
        # config uses them, so the default config reproduces the domestic-only model exactly; so are cup-only clubs.
        rs = sorted(
            (
                r
                for r in set(self.results)
                if (self.config.uses_cups or not is_cup(r.division))
                and (self.config.uses_cup_only or not (is_cup_only_team(r.home) or is_cup_only_team(r.away)))
            ),
            key=lambda r: (r.match_date, r.division, r.home),
        )
        self.results = rs
        self.teams: list[str] = sorted({r.home for r in rs} | {r.away for r in rs})
        self.tidx: dict[str, int] = {t: i for i, t in enumerate(self.teams)}
        self.divisions: list[str] = sorted({r.division for r in rs})
        self.didx: dict[str, int] = {d: i for i, d in enumerate(self.divisions)}
        n = len(rs)
        self.d = np.fromiter((r.match_date.toordinal() for r in rs), dtype=np.int64, count=n)
        self.hi = np.fromiter((self.tidx[r.home] for r in rs), dtype=np.int64, count=n)
        self.ai = np.fromiter((self.tidx[r.away] for r in rs), dtype=np.int64, count=n)
        self.yh = np.fromiter((r.home_score for r in rs), dtype=np.float64, count=n)
        self.ya = np.fromiter((r.away_score for r in rs), dtype=np.float64, count=n)
        self.di = np.fromiter((self.didx[r.division] for r in rs), dtype=np.int64, count=n)
        self._l_hi: list[int] = self.hi.tolist()
        self._l_ai: list[int] = self.ai.tolist()
        self._l_yh: list[float] = self.yh.tolist()
        self._l_ya: list[float] = self.ya.tolist()
        self._l_di: list[int] = self.di.tolist()
        self.cup_row = np.fromiter((is_cup(r.division) for r in rs), dtype=bool, count=n)
        self.neutral_row = np.fromiter((r.neutral for r in rs), dtype=bool, count=n)
        self._l_cup: list[bool] = self.cup_row.tolist()
        self._l_neutral: list[bool] = self.neutral_row.tolist()
        self.countries: list[str] = sorted({t.split("/", 1)[0] for t in self.teams})
        self.cidx: dict[str, int] = {c: i for i, c in enumerate(self.countries)}
        self.tcountry = np.fromiter((self.cidx[t.split("/", 1)[0]] for t in self.teams), dtype=np.int64, count=len(self.teams))
        # cup-only clubs (countries without league data): their own index, country and rows
        self.cup_only_teams: list[str] = [t for t in self.teams if is_cup_only_team(t)]
        self.cup_only_countries: list[str] = sorted({t.split("/", 1)[0] for t in self.cup_only_teams})
        self.u_of_team = np.full(len(self.teams), -1, dtype=np.int64)
        for u, t in enumerate(self.cup_only_teams):
            self.u_of_team[self.tidx[t]] = u
        cc_idx = {c: i for i, c in enumerate(self.cup_only_countries)}
        self.u_country = np.fromiter(
            (cc_idx[t.split("/", 1)[0]] for t in self.cup_only_teams), dtype=np.int64, count=len(self.cup_only_teams)
        )
        self.cup_only_row = (self.u_of_team[self.hi] >= 0) | (self.u_of_team[self.ai] >= 0)
        self._cup_only_cache: OrderedDict[int, CupOnlyFit] = OrderedDict()
        self._cup_only_keys: dict[str, list[str]] = defaultdict(list)
        for t in self.cup_only_teams:
            self._cup_only_keys[t.split("/", 1)[1]].append(t)
        # shot counts of the configured statistic (domestic rows that record them; cup data has none)
        stat = self.config.shot_stat if self.config.uses_shots else ""
        pairs = [r.shot_pair(stat) if stat else None for r in rs]
        self.shot_row = np.fromiter((sp is not None for sp in pairs), dtype=bool, count=n) & ~self.cup_row
        self.sh = np.fromiter((sp[0] if sp else 0 for sp in pairs), dtype=np.float64, count=n)
        self.sa = np.fromiter((sp[1] if sp else 0 for sp in pairs), dtype=np.float64, count=n)
        self._elo_cache: OrderedDict[int, tuple[list[float], list[float]]] = OrderedDict()
        self._glm_cache: OrderedDict[int, ClubGLM] = OrderedDict()
        self._shot_cache: OrderedDict[int, ClubGLM] = OrderedDict()
        self._pre_match: np.ndarray | None = None
        # name lookup: normalized football-data name -> team ids (may span countries)
        self._key_to_ids: dict[str, list[str]] = defaultdict(list)
        self._stripped_to_ids: dict[str, list[str]] = defaultdict(list)
        for t in self.teams:
            raw = t.split("/", 1)[1]
            self._key_to_ids[norm_key(raw)].append(t)
            self._stripped_to_ids[strip_affixes(norm_key(raw))].append(t)
        self._alias_keys: dict[str, str] = {norm_key(k): v for k, v in self.aliases.items() if v in self.tidx}
        for k, v in self._alias_keys.items():
            sk = strip_affixes(k)
            if sk and v not in self._stripped_to_ids[sk]:
                self._stripped_to_ids[sk].append(v)

    # ------------------------------------------------------------------ names
    def resolve(self, name: str, country: str | None = None) -> str | None:
        """Map an external club name (ESPN / StatsBomb / openfootball) to a team id; None if absent or ambiguous."""
        key = norm_key(name)
        if not key:
            return None
        if key in self._alias_keys:
            hit = self._alias_keys[key]
            if country is None or hit.startswith(country + "/"):
                return hit

        def _pick(ids: list[str]) -> str | None:
            cands = [i for i in ids if country is None or i.startswith(country + "/")]
            return cands[0] if len(cands) == 1 else None

        canon = norm_key(canonical_club_name(name))
        for k in (key, canon):
            if k in self._key_to_ids:
                got = _pick(self._key_to_ids[k])
                if got is not None:
                    return got
        for k in (strip_affixes(key), strip_affixes(canon)):
            if k and k in self._stripped_to_ids:
                got = _pick(self._stripped_to_ids[k])
                if got is not None:
                    return got
        if self._cup_only_keys and (country is None or country not in COVERED_COUNTRIES):
            return self._resolve_cup_only(name, country)
        return None

    def _resolve_cup_only(self, name: str, country: str | None) -> str | None:
        """A cup-only club by `cup_only_club_key`: the exact key, else the one club whose key starts with this one's
        words or whose words start this one ("Hapoel Be'er" -> hapoel beer sheva); None if absent or ambiguous."""
        key = cup_only_club_key(name)

        def _pick(ids: Iterable[str]) -> str | None:
            cands = [i for i in ids if country is None or i.startswith(country + "/")]
            return cands[0] if len(cands) == 1 else None

        if key in self._cup_only_keys:
            return _pick(self._cup_only_keys[key])
        words = key.split()
        if len(key) < 5:  # a short name only matches exactly
            return None
        return _pick(
            t
            for k, ids in self._cup_only_keys.items()
            for t in ids
            if len(k) >= 5 and ((kw := k.split())[: len(words)] == words or words[: len(kw)] == kw)
        )

    # ------------------------------------------------------------------ Elo
    def _elo_state_initial(self) -> tuple[list[float], list[float]]:
        """(rating per club, division index of the club's latest league match; NaN = not yet seen)."""
        return [math.nan] * len(self.teams), [math.nan] * len(self.teams)

    @staticmethod
    def _division_mean(state: tuple[list[float], list[float]], dv: int) -> float:
        """Current mean rating of the clubs whose latest league match was in division `dv` (the Elo scale's 1500
        before any club of that division has played)."""
        r, last_div = state
        vals = [r[t] for t in range(len(r)) if last_div[t] == dv]
        return sum(vals) / len(vals) if vals else 1500.0

    def _elo_run(self, state: tuple[list[float], list[float]], start: int, stop: int) -> None:
        """Apply matches [start, stop) chronologically to (ratings, latest league division per club)."""
        r, last_div = state
        cfg = self.config
        hfa, k_f = cfg.elo_home_advantage, cfg.elo_k
        k_cup = cfg.elo_cup_k
        p_m = cfg.elo_margin_power
        for k_idx in range(start, stop):
            if self._l_cup[k_idx]:
                self._elo_cup_update(r, k_idx, k_cup, hfa)
                continue
            dv = self._l_di[k_idx]
            for t in (self._l_hi[k_idx], self._l_ai[k_idx]):
                if math.isnan(r[t]):
                    r[t] = self._division_mean(state, dv)  # a new club enters at its division's current mean
                last_div[t] = dv
            h, a = self._l_hi[k_idx], self._l_ai[k_idx]
            gh, ga = self._l_yh[k_idx], self._l_ya[k_idx]
            we = 1.0 / (10.0 ** (-(r[h] - r[a] + hfa) / 400.0) + 1.0)
            g = elo_margin_multiplier(gh - ga, p_m)
            w = 1.0 if gh > ga else (0.5 if gh == ga else 0.0)
            delta = k_f * g * (w - we)
            r[h] += delta
            r[a] -= delta

    def _elo_cup_update(self, r: list[float], k_idx: int, k_cup: float, hfa: float) -> None:
        """European cup match: moves points between the clubs (and so between countries)."""
        h, a = self._l_hi[k_idx], self._l_ai[k_idx]
        if k_cup <= 0.0 or math.isnan(r[h]) or math.isnan(r[a]):
            return
        gh, ga = self._l_yh[k_idx], self._l_ya[k_idx]
        hfa_k = 0.0 if self._l_neutral[k_idx] else hfa
        we = 1.0 / (10.0 ** (-(r[h] - r[a] + hfa_k) / 400.0) + 1.0)
        g = elo_margin_multiplier(gh - ga, self.config.elo_margin_power)
        w = 1.0 if gh > ga else (0.5 if gh == ga else 0.0)
        delta = k_cup * g * (w - we)
        r[h] += delta
        r[a] -= delta

    def _elo_state_before(self, end: int) -> tuple[list[float], list[float]]:
        hit = self._elo_cache.get(end)
        if hit is not None:
            self._elo_cache.move_to_end(end)
            return hit
        stop = int(np.searchsorted(self.d, end, side="left"))
        earlier = [k for k in self._elo_cache if k <= end]
        if earlier:
            base_end = max(earlier)
            b = self._elo_cache[base_end]
            state = (list(b[0]), list(b[1]))
            start = int(np.searchsorted(self.d, base_end, side="left"))
        else:
            state = self._elo_state_initial()
            start = 0
        self._elo_run(state, start, stop)
        self._elo_cache[end] = state
        if len(self._elo_cache) > self.cache_size:
            self._elo_cache.popitem(last=False)
        return state

    @classmethod
    def _entry_rating(cls, state: tuple[list[float], list[float]], t: int, dv: int) -> float:
        """Rating team `t` carries into a match in division `dv` (division mean if it has never played)."""
        v = state[0][t]
        return cls._division_mean(state, dv) if math.isnan(v) else v

    def elo_before(self, as_of: date | datetime | str) -> np.ndarray:
        """Elo of every team using only matches dated strictly before `as_of` (NaN = never played)."""
        return np.array(self._elo_state_before(_to_date(as_of).toordinal())[0], dtype=np.float64)

    def pre_match_elo(self) -> np.ndarray:
        """(n, 2) Elo of (home, away) frozen at the START of each match date — one chronological pass."""
        if self._pre_match is not None:
            return self._pre_match
        n = len(self.d)
        state = self._elo_state_initial()
        pre = np.zeros((n, 2))
        d_list = self.d.tolist()
        i = 0
        while i < n:
            j = i
            while j < n and d_list[j] == d_list[i]:
                j += 1
            # entering clubs take their division mean before the day's matches are scored
            for k_idx in range(i, j):
                dv = self._l_di[k_idx]
                pre[k_idx, 0] = self._entry_rating(state, self._l_hi[k_idx], dv)
                pre[k_idx, 1] = self._entry_rating(state, self._l_ai[k_idx], dv)
            self._elo_run(state, i, j)
            i = j
        self._pre_match = pre
        return pre

    # ------------------------------------------------------------------ GLM
    def _snap(self, end: int) -> int:
        step = max(1, self.config.glm_refit_step_days)
        return end - (end % step)  # never later than the requested cutoff

    def glm_before(self, as_of: date | datetime | str) -> ClubGLM:
        """Fit the time-decayed division-aware Poisson GLM on matches dated strictly before `as_of`.

        With `glm_refit_step_days > 1` the cutoff is snapped DOWN to the refit grid (uses less data, never more).
        """
        end = self._snap(_to_date(as_of).toordinal())
        hit = self._glm_cache.get(end)
        if hit is not None:
            self._glm_cache.move_to_end(end)
            return hit
        cfg = self.config
        in_window = (self.d < end) & (self.d >= end - cfg.glm_window_days)
        uses_cups = math.isfinite(cfg.glm_country_tau)
        # cup matches enter the GLM only with country offsets; neutral finals (a handful a year) are left to Elo;
        # matches of cup-only clubs are fitted afterwards (`cup_only_before`), on top of this fit
        sel = np.where(in_window & (~self.cup_row | (uses_cups & ~self.neutral_row)) & ~self.cup_only_row)[0]
        n_t, n_d = len(self.teams), len(self.divisions)
        n_c = len(self.countries) if uses_cups else 0
        hi, ai, di = self.hi[sel], self.ai[sel], self.di[sel]
        yh, ya = self.yh[sel], self.ya[sel]
        w = np.power(0.5, (end - self.d[sel]) / cfg.glm_half_life_days)
        tau = cfg.glm_l2_tau
        tau_c = cfg.glm_country_tau if uses_cups else 0.0
        o_bh, o_ba, o_c = 2 * n_t, 2 * n_t + n_d, 2 * n_t + 2 * n_d
        cup_pos = np.where(self.cup_row[sel])[0] if uses_cups else np.zeros(0, dtype=np.int64)
        ch, ca = self.tcountry[hi[cup_pos]], self.tcountry[ai[cup_pos]]

        # Warm-start only from a fit on EARLIER data: a later fit's optimum would carry post-cutoff information into
        # this one through the optimiser's stopping point (caught by tests/test_leakage_canaries.py).
        theta0: np.ndarray | None = None
        earlier = [k for k in self._glm_cache if k <= end]
        if earlier:
            theta0 = self._glm_cache[max(earlier)].theta.copy()
        if theta0 is None:
            theta0 = np.zeros(2 * n_t + 2 * n_d + n_c)
            theta0[o_bh : o_bh + n_d] = math.log(1.5)
            theta0[o_ba : o_ba + n_d] = math.log(1.15)
        th = _fit_team_glm(
            hi, ai, di, yh, ya, w, n_t, n_d, tau, theta0, cup_pos=cup_pos, ch=ch, ca=ca, n_c=n_c, tau_c=tau_c
        )
        fit = ClubGLM(
            att=th[:n_t],
            dfn=th[n_t : 2 * n_t],
            base_h=th[o_bh : o_bh + n_d],
            base_a=th[o_ba : o_ba + n_d],
            theta=th,
            n_in_window=np.bincount(hi, minlength=n_t) + np.bincount(ai, minlength=n_t),
            fitted_through=end,
            country_delta=th[o_c : o_c + n_c] if n_c else np.zeros(len(self.countries)),
            uses_cups=uses_cups,
        )
        self._glm_cache[end] = fit
        if len(self._glm_cache) > self.cache_size:
            self._glm_cache.popitem(last=False)
        return fit

    def cup_only_before(self, as_of: date | datetime | str) -> CupOnlyFit | None:
        """Ratings of the cup-only clubs from non-neutral cup matches dated strictly before `as_of` (same window,
        half-life and refit grid as `glm_before`), with the league clubs' ratings, country offsets and cup bases of
        `glm_before(as_of)` held fixed. None when the config does not rate cup-only clubs."""
        if not self.config.uses_cup_only:
            return None
        end = self._snap(_to_date(as_of).toordinal())
        hit = self._cup_only_cache.get(end)
        if hit is not None:
            self._cup_only_cache.move_to_end(end)
            return hit
        cfg = self.config
        glm = self.glm_before(as_of)
        in_window = (self.d < end) & (self.d >= end - cfg.glm_window_days)
        # a competition's scoring bases come from league-club matches of the league fit; one without any in the
        # window (its first matchdays) has none, so its cup-only matches are neither fitted nor rated
        cup_rows = in_window & self.cup_row & ~self.neutral_row
        fitted_cups = frozenset(int(v) for v in np.unique(self.di[cup_rows & ~self.cup_only_row]))
        sel = np.where(cup_rows & self.cup_only_row & np.isin(self.di, list(fitted_cups)))[0]
        n_u, n_c = len(self.cup_only_teams), len(self.cup_only_countries)
        hi, ai, di = self.hi[sel], self.ai[sel], self.di[sel]
        uh, ua = self.u_of_team[hi], self.u_of_team[ai]
        h_lg, a_lg = uh < 0, ua < 0
        # the league side's known terms: its attack / defence and country offset from the league fit
        d_h = np.where(h_lg, glm.country_delta[self.tcountry[hi]], 0.0)
        d_a = np.where(a_lg, glm.country_delta[self.tcountry[ai]], 0.0)
        fixed_h = glm.base_h[di] + np.where(h_lg, glm.att[hi], 0.0) + np.where(a_lg, glm.dfn[ai], 0.0) + d_h - d_a
        fixed_a = glm.base_a[di] + np.where(a_lg, glm.att[ai], 0.0) + np.where(h_lg, glm.dfn[hi], 0.0) - d_h + d_a
        ch = np.where(uh >= 0, self.u_country[np.maximum(uh, 0)], -1)
        ca = np.where(ua >= 0, self.u_country[np.maximum(ua, 0)], -1)
        theta0: np.ndarray | None = None
        earlier = [k for k in self._cup_only_cache if k <= end]  # earlier-data warm start only (see glm_before)
        if earlier:
            theta0 = self._cup_only_cache[max(earlier)].theta.copy()
        if theta0 is None:
            theta0 = np.zeros(2 * n_u + n_c + 1)
        if len(sel):
            w = np.power(0.5, (end - self.d[sel]) / cfg.glm_half_life_days)
            th = _fit_cup_only_glm(
                self.yh[sel], self.ya[sel], w, fixed_h, fixed_a, uh, ua, ch, ca, n_u, n_c,
                cfg.cup_only_l2_tau, cfg.cup_only_country_tau, theta0,
            )
        else:
            th = theta0
        eps, mean = th[2 * n_u : 2 * n_u + n_c], float(th[2 * n_u + n_c])
        fit = CupOnlyFit(
            att=th[:n_u],
            dfn=th[n_u : 2 * n_u],
            strength=mean + eps[self.u_country] if n_u else np.zeros(0),
            country_eps=eps,
            mean=mean,
            theta=th,
            n_in_window=np.bincount(uh[uh >= 0], minlength=n_u) + np.bincount(ua[ua >= 0], minlength=n_u),
            fitted_cups=fitted_cups,
        )
        self._cup_only_cache[end] = fit
        if len(self._cup_only_cache) > self.cache_size:
            self._cup_only_cache.popitem(last=False)
        return fit

    def shots_before(self, as_of: date | datetime | str) -> ClubGLM | None:
        """Time-decayed L2 Poisson GLM on the configured shot counts of domestic matches dated strictly before
        `as_of` (same window and refit grid as `glm_before`); None when the config does not use shots."""
        if not self.config.uses_shots:
            return None
        end = self._snap(_to_date(as_of).toordinal())
        hit = self._shot_cache.get(end)
        if hit is not None:
            self._shot_cache.move_to_end(end)
            return hit
        cfg = self.config
        sel = np.where((self.d < end) & (self.d >= end - cfg.glm_window_days) & self.shot_row)[0]
        n_t, n_d = len(self.teams), len(self.divisions)
        hi, ai, di = self.hi[sel], self.ai[sel], self.di[sel]
        yh, ya = self.sh[sel], self.sa[sel]
        o_bh, o_ba = 2 * n_t, 2 * n_t + n_d
        theta0: np.ndarray | None = None
        earlier = [k for k in self._shot_cache if k <= end]  # earlier-data warm start only (see glm_before)
        if earlier:
            theta0 = self._shot_cache[max(earlier)].theta.copy()
        if theta0 is None:
            theta0 = np.zeros(2 * n_t + 2 * n_d)
            if len(sel):
                theta0[o_bh : o_bh + n_d] = math.log(max(float(yh.mean()), 0.1))
                theta0[o_ba : o_ba + n_d] = math.log(max(float(ya.mean()), 0.1))
        if len(sel):
            w = np.power(0.5, (end - self.d[sel]) / cfg.shot_half_life_days)
            th = _fit_team_glm(hi, ai, di, yh, ya, w, n_t, n_d, cfg.shot_l2_tau, theta0, clip=(-3.0, 5.0))
        else:
            th = theta0
        fit = ClubGLM(
            att=th[:n_t],
            dfn=th[n_t : 2 * n_t],
            base_h=th[o_bh : o_bh + n_d],
            base_a=th[o_ba : o_ba + n_d],
            theta=th,
            n_in_window=np.bincount(hi, minlength=n_t) + np.bincount(ai, minlength=n_t),
            fitted_through=end,
            country_delta=np.zeros(len(self.countries)),
        )
        self._shot_cache[end] = fit
        if len(self._shot_cache) > self.cache_size:
            self._shot_cache.popitem(last=False)
        return fit

    # ------------------------------------------------------------------ short-term club state
    def _team_history(self) -> None:
        """Per-club league row indices (date order), built on first use."""
        if getattr(self, "_t_lrows", None) is not None:
            return
        rows: list[list[int]] = [[] for _ in self.teams]
        for k, (h, a) in enumerate(zip(self._l_hi, self._l_ai, strict=True)):
            if not self.cup_row[k]:
                rows[h].append(k)
                rows[a].append(k)
        self._t_lrows = [np.array(r, dtype=np.int64) for r in rows]
        self._t_ldays = [self.d[r] for r in self._t_lrows]
        self._div_tier = np.array(
            [float(ALL_DIVISIONS[dv][1]) if dv in ALL_DIVISIONS else math.nan for dv in self.divisions]
        )

    def club_inputs(
        self, t: int, cutoff: int, dv: int, glm: ClubGLM, form_matches: int | None = None
    ) -> ClubInputs:
        """Short-term state of club `t` from its matches dated strictly before ordinal `cutoff`, for a fixture in
        division `dv` (form is measured against that division's mean goals in `glm`, the fit for this cutoff).
        `form_matches` overrides the config's form window length (the fit script tries several)."""
        self._team_history()
        lr, ld = self._t_lrows[t], self._t_ldays[t]
        j = int(np.searchsorted(ld, cutoff, side="left"))
        n_form = self.config.form_matches if form_matches is None else form_matches
        last = lr[max(0, j - n_form) : j]
        if len(last):
            home = self.hi[last] == t
            m = 0.5 * (math.exp(float(glm.base_h[dv])) + math.exp(float(glm.base_a[dv])))
            gf_dev = float(np.where(home, self.yh[last], self.ya[last]).mean()) - m
            ga_dev = float(np.where(home, self.ya[last], self.yh[last]).mean()) - m
        else:
            gf_dev = ga_dev = 0.0
        tier_now = float(self._div_tier[dv])
        lo = int(np.searchsorted(ld, cutoff - self.config.glm_window_days, side="left"))
        win = lr[lo:j]
        tier_gap = 0.0
        if len(win) and not math.isnan(tier_now):
            w = np.power(0.5, (cutoff - self.d[win]) / self.config.glm_half_life_days)
            tier_gap = float(np.sum(w * (self._div_tier[self.di[win]] - tier_now)) / np.sum(w))
        return ClubInputs(gf_dev, ga_dev, tier_gap)

    # ------------------------------------------------------------------ fixtures & prediction
    def last_division_before(self, team: str, as_of: date | datetime | str) -> str | None:
        """The division `team` most recently played a league match in, strictly before `as_of` (cups ignored)."""
        ti = self.tidx.get(team)
        if ti is None:
            return None
        stop = int(np.searchsorted(self.d, _to_date(as_of).toordinal(), side="left"))
        rows = np.where(((self.hi[:stop] == ti) | (self.ai[:stop] == ti)) & ~self.cup_row[:stop])[0]
        return self.divisions[int(self.di[rows[-1]])] if len(rows) else None

    def find_fixture(
        self, home_id: str, away_id: str, on_date: date | datetime | str, tol_days: int = 1
    ) -> tuple[int, bool] | None:
        hi_i, ai_i = self.tidx.get(home_id), self.tidx.get(away_id)
        if hi_i is None or ai_i is None:
            return None
        d0 = _to_date(on_date).toordinal()
        lo = int(np.searchsorted(self.d, d0 - tol_days, side="left"))
        hi_end = int(np.searchsorted(self.d, d0 + tol_days, side="right"))
        for k_idx in range(lo, hi_end):
            if self.hi[k_idx] == hi_i and self.ai[k_idx] == ai_i:
                return k_idx, True
            if self.hi[k_idx] == ai_i and self.ai[k_idx] == hi_i:
                return k_idx, False
        return None

    def results_through(self, on_date: date | datetime | str, *, cups: bool = False) -> date | None:
        """Date of the latest league result (or European cup result, `cups=True`) strictly before `on_date`."""
        d = self.d[self.cup_row] if cups else self.d[~self.cup_row]
        i = int(np.searchsorted(d, _to_date(on_date).toordinal(), side="left"))
        return date.fromordinal(int(d[i - 1])) if i > 0 else None

    def predict_ids(
        self,
        home_id: str,
        away_id: str,
        on_date: date | datetime | str,
        *,
        neutral: bool = False,
        division: str | None = None,
    ) -> tuple[float, float] | None:
        """Pre-match (λ_H, λ_A) for resolved team ids using only results strictly before kickoff.

        Leak-safe cutoff: the EARLIER of `on_date` and this fixture's own date in the dataset (feeds disagree by
        ±1 day around midnight kick-offs), so a match never feeds its own prior.
        """
        if home_id == away_id or home_id not in self.tidx or away_id not in self.tidx:
            return None
        d0 = _to_date(on_date)
        found = self.find_fixture(home_id, away_id, d0)
        cutoff = d0
        if found is not None:
            k_idx, same = found
            cutoff = min(d0, date.fromordinal(int(self.d[k_idx])))
            division = division or self.divisions[int(self.di[k_idx])]
            neutral = neutral or bool(self.neutral_row[k_idx])
        hi_i, ai_i = self.tidx[home_id], self.tidx[away_id]
        if self.u_of_team[hi_i] >= 0 or self.u_of_team[ai_i] >= 0:
            return self._predict_cup_only(hi_i, ai_i, cutoff, division, neutral)
        glm = self.glm_before(cutoff)
        if min(int(glm.n_in_window[hi_i]), int(glm.n_in_window[ai_i])) < self.config.min_matches:
            return None
        if is_cup(division) and not glm.uses_cups:
            division = None  # cup scoring bases are only fitted alongside country offsets
        if division is not None and division in self.didx:
            dh = da = self.didx[division]
        else:
            div_h = self.last_division_before(home_id, cutoff)
            div_a = self.last_division_before(away_id, cutoff)
            if div_h is None or div_a is None:
                return None
            dh, da = self.didx[div_h], self.didx[div_a]
        bh = 0.5 * (float(glm.base_h[dh]) + float(glm.base_h[da]))
        ba = 0.5 * (float(glm.base_a[dh]) + float(glm.base_a[da]))
        if neutral:
            bh = ba = 0.5 * (bh + ba)
        state = self._elo_state_before(cutoff.toordinal())
        delta = (self._entry_rating(state, hi_i, dh) - self._entry_rating(state, ai_i, da)) / 400.0
        c1, c2 = self.config.elo_lambda_coefs[:2]
        w = self.config.blend_w_glm
        c_h, c_a = int(self.tcountry[hi_i]), int(self.tcountry[ai_i])
        league = float(glm.country_delta[c_h] - glm.country_delta[c_a]) if c_h != c_a else 0.0
        shots = self.shots_before(cutoff) if c_h == c_a else None  # shot ratings live on one country's scale
        # a club with no shot-recorded match in the window has no shot rating, whatever the rating threshold
        if shots is not None and min(int(shots.n_in_window[hi_i]), int(shots.n_in_window[ai_i])) >= shot_threshold(self.config):
            w_g, w_s, w_e = self.config.blend_with_shots
            s = self.config.shot_link
            s_h = s * (float(shots.att[hi_i]) + float(shots.dfn[ai_i]))
            s_a = s * (float(shots.att[ai_i]) + float(shots.dfn[hi_i]))
            g_h = float(glm.att[hi_i]) + float(glm.dfn[ai_i])
            g_a = float(glm.att[ai_i]) + float(glm.dfn[hi_i])
            log_h = bh + w_g * g_h + w_s * s_h + w_e * (c1 * delta + c2 * delta * delta)
            log_a = ba + w_g * g_a + w_s * s_a + w_e * (-c1 * delta + c2 * delta * delta)
        else:
            log_h = bh + w * (float(glm.att[hi_i]) + float(glm.dfn[ai_i]) + league) + (1.0 - w) * (c1 * delta + c2 * delta * delta)
            log_a = ba + w * (float(glm.att[ai_i]) + float(glm.dfn[hi_i]) - league) + (1.0 - w) * (-c1 * delta + c2 * delta * delta)
        if c_h == c_a and self.config.uses_adjustments:  # fitted on (same-country) league matches only
            co = cutoff.toordinal()
            adj_h, adj_a = adjustment_terms(
                self.config, self.club_inputs(hi_i, co, dh, glm), self.club_inputs(ai_i, co, da, glm)
            )
            log_h += float(adj_h)
            log_a += float(adj_a)
        return math.exp(log_h), math.exp(log_a)

    def _predict_cup_only(
        self, hi_i: int, ai_i: int, cutoff: date, division: str | None, neutral: bool
    ) -> tuple[float, float] | None:
        """(λ_H, λ_A) of a European cup fixture with a cup-only club (module docstring): None outside a cup, in a cup
        whose scoring bases the league fit has not estimated yet, or when a club has fewer than `min_matches` matches
        in its fit's window."""
        if not (is_cup(division) and division in self.didx):
            return None
        fit = self.cup_only_before(cutoff)
        if fit is None or self.didx[division] not in fit.fitted_cups:  # type: ignore[index]
            return None
        glm = self.glm_before(cutoff)

        def _side(t: int) -> tuple[float, float, float] | None:
            u = int(self.u_of_team[t])
            if u >= 0:
                if int(fit.n_in_window[u]) < self.config.min_matches:
                    return None
                return float(fit.att[u]), float(fit.dfn[u]), float(fit.strength[u])
            if int(glm.n_in_window[t]) < self.config.min_matches:
                return None
            return float(glm.att[t]), float(glm.dfn[t]), float(glm.country_delta[self.tcountry[t]])

        h, a = _side(hi_i), _side(ai_i)
        if h is None or a is None:
            return None
        dv = self.didx[division]  # type: ignore[index]
        bh, ba = float(glm.base_h[dv]), float(glm.base_a[dv])
        if neutral:
            bh = ba = 0.5 * (bh + ba)
        gap = h[2] - a[2]
        return math.exp(bh + h[0] + a[1] + gap), math.exp(ba + a[0] + h[1] - gap)

    def predict_lambdas(
        self,
        home: str,
        away: str,
        on_date: date | datetime | str,
        *,
        neutral: bool = False,
        division: str | None = None,
        country: str | None = None,
    ) -> tuple[float, float] | None:
        """Name-level wrapper around `predict_ids` (returns None when either club cannot be resolved)."""
        h = self.resolve(home, country)
        a = self.resolve(away, country)
        if h is None or a is None:
            return None
        return self.predict_ids(h, a, on_date, neutral=neutral, division=division)

    def with_config(self, config: ClubPriorConfig) -> ClubRatingsIndex:
        return ClubRatingsIndex(self.results, config=config, aliases=self.aliases, cache_size=self.cache_size)

    def set_cup_only_shrinkage(self, l2_tau: float, country_tau: float) -> None:
        """Change the cup-only L2 strengths in place, keeping the league fits already cached: they do not depend on
        them (the fit script's grid search)."""
        self.config = replace(self.config, cup_only_l2_tau=l2_tau, cup_only_country_tau=country_tau)
        self._cup_only_cache.clear()


def learn_aliases_from_fixtures(
    index: ClubRatingsIndex,
    fixtures: Iterable[tuple[date, str, str, int, int, str | None]],
    tol_days: int = 1,
    min_votes: int = 2,
    min_purity: float = 0.6,
) -> dict[str, str]:
    """Learn external-name -> team-id aliases by matching played fixtures on (date ± tol, exact score, division).

    `fixtures`: (date, home name, away name, home goals, away goals, football-data division or None). A name maps to
    the team id found in most of its fixtures that match any result, kept only when that is >= `min_votes` fixtures
    and >= `min_purity` of them. The share counts fixtures, not candidates: on a busy matchday several results share
    the score, and counting each of them against the name (as before plan 07, item 12) kept a club with a full season
    of fixtures, such as ESPN's "Sheffield Wed", from ever reaching it. Several names may map to one id (a club's
    spellings, "Tottenham Hotspur" and "Tottenham Hotspur FC").
    """
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    matched: Counter[str] = Counter()
    for d0, h_name, a_name, hs, as_, div in fixtures:
        o = d0.toordinal()
        lo = int(np.searchsorted(index.d, o - tol_days, side="left"))
        hi_end = int(np.searchsorted(index.d, o + tol_days, side="right"))
        cands_h: set[str] = set()
        cands_a: set[str] = set()
        for k_idx in range(lo, hi_end):
            if index.yh[k_idx] != hs or index.ya[k_idx] != as_:
                continue
            if div is not None and index.divisions[int(index.di[k_idx])] != div:
                continue
            cands_h.add(index.teams[int(index.hi[k_idx])])
            cands_a.add(index.teams[int(index.ai[k_idx])])
        for nm, cands in ((h_name, cands_h), (a_name, cands_a)):
            if cands:
                matched[nm] += 1
                votes[nm].update(cands)
    out: dict[str, str] = {}
    for nm, cnt in votes.items():
        tid, top = cnt.most_common(1)[0]
        if top >= min_votes and top / matched[nm] >= min_purity:
            out[nm] = tid
    return out


def fit_elo_link(
    index: ClubRatingsIndex,
    rows: np.ndarray,
    base_h: np.ndarray,
    base_a: np.ndarray,
) -> tuple[float, ...]:
    """Poisson-MLE (c1, c2) of the Elo -> goals link around given per-row division bases (log scale)."""
    pre = index.pre_match_elo()
    dr = (pre[rows, 0] - pre[rows, 1]) / 400.0
    yh, ya = index.yh[rows], index.ya[rows]

    def _nll(c: np.ndarray) -> float:
        eh = base_h + c[0] * dr + c[1] * dr * dr
        ea = base_a - c[0] * dr + c[1] * dr * dr
        return float(np.sum(np.exp(eh) - yh * eh + np.exp(ea) - ya * ea))

    res = minimize(_nll, np.array([0.7, 0.0]), method="BFGS")
    return tuple(round(float(v), 4) for v in res.x)


# openfootball/football.json league code -> football-data division (used only to learn name aliases)
OPENFOOTBALL_TO_DIVISION: dict[str, str] = {
    "en.1": "E0",
    "en.2": "E1",
    "es.1": "SP1",
    "es.2": "SP2",
    "de.1": "D1",
    "de.2": "D2",
    "it.1": "I1",
    "it.2": "I2",
    "fr.1": "F1",
    "fr.2": "F2",
    "nl.1": "N1",
    "pt.1": "P1",
    "sco.1": "SC0",
    "be.1": "B1",
    "tr.1": "T1",
    "at.1": "AUT",
}


@dataclass(frozen=True)
class SeasonFallbackConfig:
    """Shrinkage of the in-competition walk-forward fallback (fitted in `scripts/fit_and_backtest.py`)."""

    global_home_goals: float = 1.5
    global_away_goals: float = 1.15
    k_team: float = 6.0
    k_base: float = 20.0

    @classmethod
    def from_fitted(cls, fallback: SeasonFallbackFit) -> SeasonFallbackConfig:
        return cls(
            global_home_goals=fallback.global_home_goals,
            global_away_goals=fallback.global_away_goals,
            k_team=fallback.k_team,
            k_base=fallback.k_base,
        )


class _SeasonStats:
    def __init__(self) -> None:
        self.gf: dict[Any, float] = defaultdict(float)
        self.ga: dict[Any, float] = defaultdict(float)
        self.n: dict[Any, int] = defaultdict(int)
        self.sum_h = 0.0
        self.sum_a = 0.0
        self.n_matches = 0

    def add(self, h: Any, a: Any, hs: float, as_: float) -> None:
        self.gf[h] += hs
        self.ga[h] += as_
        self.n[h] += 1
        self.gf[a] += as_
        self.ga[a] += hs
        self.n[a] += 1
        self.sum_h += hs
        self.sum_a += as_
        self.n_matches += 1

    def pair(self, h: Any, a: Any, base_h: float, base_a: float, k_team: float, k_base: float) -> tuple[float, float]:
        mh = (self.sum_h + k_base * base_h) / (self.n_matches + k_base)
        ma = (self.sum_a + k_base * base_a) / (self.n_matches + k_base)
        m = 0.5 * (mh + ma)

        def _att(t: Any) -> float:
            return (self.gf[t] + k_team * m) / (self.n[t] + k_team) / m

        def _def(t: Any) -> float:
            return (self.ga[t] + k_team * m) / (self.n[t] + k_team) / m

        return mh * _att(h) * _def(a), ma * _att(a) * _def(h)


def season_walkforward_lambdas_series(
    fixtures: Sequence[tuple[date, Any, Any, int, int]],
    base_h: float,
    base_a: float,
    k_team: float,
    k_base: float,
) -> list[tuple[float, float]]:
    """Pre-match (λ_H, λ_A) for every fixture of one competition, each using only results from EARLIER dates.

    `fixtures` must be chronological (date, home, away, home goals, away goals).
    """
    st = _SeasonStats()
    out: list[tuple[float, float]] = []
    pending: list[tuple[Any, Any, int, int]] = []
    cur: date | None = None
    for d, h, a, hs, as_ in fixtures:
        if d != cur:
            for p in pending:
                st.add(*p)
            pending = []
            cur = d
        out.append(st.pair(h, a, base_h, base_a, k_team, k_base))
        pending.append((h, a, hs, as_))
    return out


def season_walkforward_lambdas(
    history: Iterable[tuple[date, Any, Any, int, int]],
    home: Any,
    away: Any,
    kickoff: date | datetime | str,
    config: SeasonFallbackConfig | None = None,
) -> tuple[float, float]:
    """Leak-free fallback for one fixture: `history` rows dated on/after `kickoff` are ignored."""
    cfg = config or SeasonFallbackConfig()
    cut = _to_date(kickoff)
    st = _SeasonStats()
    for d, h, a, hs, as_ in history:
        if d < cut:
            st.add(h, a, hs, as_)
    return st.pair(home, away, cfg.global_home_goals, cfg.global_away_goals, cfg.k_team, cfg.k_base)

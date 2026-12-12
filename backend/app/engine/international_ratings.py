"""Leak-Free National-Team Pre-Match Priors: eloratings-style Elo x Neutral-Aware Time-Decayed Poisson GLM.

Built ONLY from full-international results played strictly before the kickoff date
(`martj42/international_results`, CC0, 50,000+ matches since 1872):

  1. Elo after the eloratings.net method, with its constants fitted: K = k_base × (eloratings K / 30)^q, where the
     eloratings K is 60 World Cup / 50 continental finals / 40 qualifiers & Nations League / 30 other / 20 friendlies
     (q = 0: every match counts the same, q = 1: the eloratings.net weighting); goal-difference multiplier
     g(margin)^p (p = 0: margin ignored, p = 1: eloratings.net); home advantage in Elo points. Mapped to goals:
        log λ_H = c0 + c1·Δ + c2·home + c4·Δ² + c5·major      Δ = (Elo_H − Elo_A) / 400
        log λ_A = c0 − c1·Δ + c3·home + c4·Δ² + c5·major
  2. Time-decayed (half-life 3 years) L2 Poisson GLM with team attack / defence and separate home / away venue
     effects that apply only when the match is NOT on neutral ground:
        log λ_H = b + att_H + def_A + h_H·home              log λ_A = b + att_A + def_H + h_A·home
  3. Geometric blend:  log λ = w·log λ_GLM + (1 − w)·log λ_Elo

Every hyper-parameter (GLM half-life, L2 tau, friendly weight, window; Elo k_base, q, p, home advantage; the minimum
number of matches to rate a team) and the Elo link and blend weight are selected by `scripts/fit_and_backtest.py` by
walk-forward validation on competitive internationals (Jul 2016 – Dec 2022), strictly before every holdout
tournament; the defaults below are only used before the first calibration.
"""

from __future__ import annotations

import csv
import io
import math
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

import numpy as np
from scipy.optimize import minimize

INTERNATIONAL_RESULTS_URL = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"

MAJOR_TOURNAMENTS = frozenset(
    {
        "FIFA World Cup",
        "UEFA Euro",
        "Copa América",
        "African Cup of Nations",
        "AFC Asian Cup",
        "Gold Cup",
        "Confederations Cup",
    }
)

HostSide = Literal["home", "away"] | None

MIN_MATCHES_IN_WINDOW = 3

# Explicit spellings used by StatsBomb / ESPN / FIFA that differ from the dataset's canonical names.
# Keys are normalized with `_norm_key` (accent-free, lower-case, "&" -> "and", "St." -> "saint").
_ALIASES: dict[str, str] = {
    "cape verde islands": "Cape Verde",
    "cabo verde": "Cape Verde",
    "congo dr": "DR Congo",
    "dr congo": "DR Congo",
    "d. r. congo": "DR Congo",
    "democratic republic of the congo": "DR Congo",
    "congo republic": "Congo",
    "republic of the congo": "Congo",
    "cote d'ivoire": "Ivory Coast",
    "cote divoire": "Ivory Coast",
    "turkiye": "Turkey",
    "usa": "United States",
    "united states of america": "United States",
    "korea republic": "South Korea",
    "republic of korea": "South Korea",
    "s. korea": "South Korea",
    "korea dpr": "North Korea",
    "dpr korea": "North Korea",
    "n. korea": "North Korea",
    "ir iran": "Iran",
    "czechia": "Czech Republic",
    "czech rep.": "Czech Republic",
    "china pr": "China",
    "ireland": "Republic of Ireland",
    "rep. of ireland": "Republic of Ireland",
    "republic of ireland": "Republic of Ireland",
    "n. ireland": "Northern Ireland",
    "bosnia-herzegovina": "Bosnia and Herzegovina",
    "bosnia-herz.": "Bosnia and Herzegovina",
    "bosnia": "Bosnia and Herzegovina",
    "macedonia": "North Macedonia",
    "fyr macedonia": "North Macedonia",
    "n. macedonia": "North Macedonia",
    "chinese taipei": "Taiwan",
    "brunei darussalam": "Brunei",
    "swaziland": "Eswatini",
    "the gambia": "Gambia",
    "guinea bissau": "Guinea-Bissau",
    "eq. guinea": "Equatorial Guinea",
    "east timor": "Timor-Leste",
    "us virgin islands": "United States Virgin Islands",
    "kyrgyz republic": "Kyrgyzstan",
    "uae": "United Arab Emirates",
    "holland": "Netherlands",
    "viet nam": "Vietnam",
    "lao pdr": "Laos",
    "hong kong, china": "Hong Kong",
    "saudi": "Saudi Arabia",
    "bosnia and herz.": "Bosnia and Herzegovina",
}


def _strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _norm_key(name: str) -> str:
    s = _strip_accents(str(name or "")).lower().replace("’", "'").replace("`", "'").replace("&", " and ")
    s = re.sub(r"\bst\.?\s+", "saint ", s)
    return " ".join(s.split())


def is_major_tournament(tournament: str) -> bool:
    return tournament in MAJOR_TOURNAMENTS


def elo_k_factor(tournament: str) -> float:
    """eloratings.net K-factor by match importance."""
    t = tournament.lower()
    if t == "fifa world cup":
        return 60.0
    if tournament in MAJOR_TOURNAMENTS:
        return 50.0
    if "qualification" in t or "nations league" in t:
        return 40.0
    if t == "friendly":
        return 20.0
    return 30.0


def _to_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


@dataclass(frozen=True)
class InternationalResult:
    match_date: date
    home: str
    away: str
    home_score: int
    away_score: int
    tournament: str
    neutral: bool


def parse_international_results_csv(text: str) -> list[InternationalResult]:
    """Parse `results.csv` (date, home_team, away_team, home_score, away_score, tournament, city, country, neutral)."""
    out: list[InternationalResult] = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            hs, as_ = int(r["home_score"]), int(r["away_score"])
            d = date.fromisoformat(r["date"].strip())
        except (KeyError, TypeError, ValueError):
            continue  # unplayed fixtures carry "NA" scores
        out.append(
            InternationalResult(
                match_date=d,
                home=r["home_team"].strip(),
                away=r["away_team"].strip(),
                home_score=hs,
                away_score=as_,
                tournament=(r.get("tournament") or "").strip(),
                neutral=(r.get("neutral") or "").strip().upper() == "TRUE",
            )
        )
    out.sort(key=lambda x: x.match_date)
    return out


def elo_margin_multiplier(goal_diff: float, power: float = 1.0) -> float:
    """eloratings.net goal-margin multiplier (1, 1.5, (11 + margin) / 8) raised to a fitted power: 0 ignores the
    margin, 1 is the eloratings.net weighting."""
    gd = abs(goal_diff)
    g = 1.0 if gd <= 1 else (1.5 if gd == 2 else (11.0 + gd) / 8.0)
    return g if power == 1.0 else g**power


@dataclass(frozen=True)
class InternationalPriorConfig:
    glm_half_life_days: float = 1095.0
    glm_l2_tau: float = 0.6
    glm_friendly_weight: float = 1.0
    glm_window_days: int = 3650
    elo_home_advantage: float = 60.0
    elo_k_base: float = 30.0  # K of an "other tournament" match; the other match types scale from it
    elo_k_importance_power: float = 1.0  # q: 0 = equal K for every match, 1 = eloratings.net K ratios
    elo_margin_power: float = 1.0  # p: 0 = goal margin ignored, 1 = eloratings.net multiplier
    min_matches: int = MIN_MATCHES_IN_WINDOW  # fewer matches in the window -> not rated (the app falls back)
    elo_lambda_coefs: tuple[float, ...] = (0.3007, 0.8853, 0.0492, -0.3350, -0.0901, -0.1457)
    blend_w_glm: float = 0.6

    @classmethod
    def from_calibrated_params(cls, params: dict[str, Any] | None) -> InternationalPriorConfig:
        block = (params or {}).get("international_prior") or {}
        if not block:
            return cls()
        glm = block.get("glm") or {}
        elo = block.get("elo") or {}
        base = cls()
        coefs = elo.get("lambda_coefs") or base.elo_lambda_coefs
        return cls(
            glm_half_life_days=float(glm.get("half_life_days", base.glm_half_life_days)),
            glm_l2_tau=float(glm.get("l2_tau", base.glm_l2_tau)),
            glm_friendly_weight=float(glm.get("friendly_weight", base.glm_friendly_weight)),
            glm_window_days=int(glm.get("window_days", base.glm_window_days)),
            elo_home_advantage=float(elo.get("home_advantage", base.elo_home_advantage)),
            elo_k_base=float(elo.get("k_base", base.elo_k_base)),
            elo_k_importance_power=float(elo.get("k_importance_power", base.elo_k_importance_power)),
            elo_margin_power=float(elo.get("margin_power", base.elo_margin_power)),
            min_matches=int(block.get("min_matches", base.min_matches)),
            elo_lambda_coefs=tuple(float(c) for c in coefs),
            blend_w_glm=float(block.get("blend_w_glm", base.blend_w_glm)),
        )


@dataclass(frozen=True)
class InternationalGLM:
    att: np.ndarray
    dfn: np.ndarray
    home_h: float
    home_a: float
    intercept: float
    theta: np.ndarray
    n_in_window: np.ndarray


def elo_lambdas(
    coefs: Sequence[float] | np.ndarray, delta: np.ndarray | float, home: np.ndarray | float, major: np.ndarray | float
) -> tuple[np.ndarray, np.ndarray]:
    """Map Elo difference Δ = (Elo_H − Elo_A)/400 to (λ_H, λ_A) with the fitted log-linear Poisson link."""
    c = coefs
    dr = np.asarray(delta, dtype=np.float64)
    hm = np.asarray(home, dtype=np.float64)
    mj = np.asarray(major, dtype=np.float64)
    eh = c[0] + c[1] * dr + c[2] * hm + c[4] * dr * dr + c[5] * mj
    ea = c[0] - c[1] * dr + c[3] * hm + c[4] * dr * dr + c[5] * mj
    return np.exp(eh), np.exp(ea)


@dataclass
class InternationalRatingsIndex:
    """Indexed international results with as-of-date Elo snapshots, GLM fits and pre-match λ predictions."""

    results: Sequence[InternationalResult]
    config: InternationalPriorConfig = field(default_factory=InternationalPriorConfig)
    cache_size: int = 96

    def __post_init__(self) -> None:
        rs = sorted(self.results, key=lambda r: r.match_date)
        self.results = rs
        self.teams: list[str] = sorted({r.home for r in rs} | {r.away for r in rs})
        self.tidx: dict[str, int] = {t: i for i, t in enumerate(self.teams)}
        self._key_to_team: dict[str, str] = {}
        for t in self.teams:
            self._key_to_team.setdefault(_norm_key(t), t)
        n = len(rs)
        self.d = np.fromiter((r.match_date.toordinal() for r in rs), dtype=np.int64, count=n)
        self.hi = np.fromiter((self.tidx[r.home] for r in rs), dtype=np.int64, count=n)
        self.ai = np.fromiter((self.tidx[r.away] for r in rs), dtype=np.int64, count=n)
        self.yh = np.fromiter((r.home_score for r in rs), dtype=np.float64, count=n)
        self.ya = np.fromiter((r.away_score for r in rs), dtype=np.float64, count=n)
        self.neutral = np.fromiter((1.0 if r.neutral else 0.0 for r in rs), dtype=np.float64, count=n)
        self.friendly = np.fromiter((r.tournament == "Friendly" for r in rs), dtype=bool, count=n)
        self.major = np.fromiter((1.0 if r.tournament in MAJOR_TOURNAMENTS else 0.0 for r in rs), dtype=np.float64, count=n)
        cfg = self.config
        k_elo = np.fromiter((elo_k_factor(r.tournament) for r in rs), dtype=np.float64, count=n)
        q = float(cfg.elo_k_importance_power)
        # k_base * (k_elo / 30)^q, written so the default (k_base 30, q 1) reproduces the eloratings.net K exactly
        self.k = (float(cfg.elo_k_base) / 30.0) * np.power(k_elo, q) * 30.0 ** (1.0 - q)
        # Plain-list mirrors: the sequential Elo pass is ~20x faster on Python floats than on numpy scalars
        self._l_hi: list[int] = self.hi.tolist()
        self._l_ai: list[int] = self.ai.tolist()
        self._l_yh: list[float] = self.yh.tolist()
        self._l_ya: list[float] = self.ya.tolist()
        self._l_neu: list[float] = self.neutral.tolist()
        self._l_k: list[float] = self.k.tolist()
        self._elo_cache: OrderedDict[int, np.ndarray] = OrderedDict()
        self._glm_cache: OrderedDict[int, InternationalGLM] = OrderedDict()
        self._pre_match_elo: np.ndarray | None = None

    # ------------------------------------------------------------------ names
    def resolve(self, name: str) -> str | None:
        key = _norm_key(name)
        if not key:
            return None
        alias = _ALIASES.get(key)
        if alias is not None and alias in self.tidx:
            return alias
        return self._key_to_team.get(key)

    # ------------------------------------------------------------------ Elo
    def _elo_run(self, r: list[float], start: int, stop: int) -> None:
        """Apply matches [start, stop) in chronological order to ratings list `r` (in place)."""
        hfa = float(self.config.elo_home_advantage)
        p_m = float(self.config.elo_margin_power)
        l_hi, l_ai, l_yh, l_ya, l_neu, l_k = self._l_hi, self._l_ai, self._l_yh, self._l_ya, self._l_neu, self._l_k
        for k_idx in range(start, stop):
            h, a = l_hi[k_idx], l_ai[k_idx]
            gh, ga = l_yh[k_idx], l_ya[k_idx]
            dr = r[h] - r[a] + (0.0 if l_neu[k_idx] else hfa)
            we = 1.0 / (10.0 ** (-dr / 400.0) + 1.0)
            g = elo_margin_multiplier(gh - ga, p_m)
            w = 1.0 if gh > ga else (0.5 if gh == ga else 0.0)
            delta = l_k[k_idx] * g * (w - we)
            r[h] += delta
            r[a] -= delta

    def elo_before(self, as_of: date | datetime | str) -> np.ndarray:
        """Ratings of every team using only matches dated strictly before `as_of`."""
        end = _to_date(as_of).toordinal()
        hit = self._elo_cache.get(end)
        if hit is not None:
            self._elo_cache.move_to_end(end)
            return hit
        stop = int(np.searchsorted(self.d, end, side="left"))
        # Resume from the latest cached snapshot at or before `end` instead of replaying all history
        earlier = [k for k in self._elo_cache if k <= end]
        if earlier:
            base_end = max(earlier)
            r = self._elo_cache[base_end].tolist()
            start = int(np.searchsorted(self.d, base_end, side="left"))
        else:
            r = [1500.0] * len(self.teams)
            start = 0
        self._elo_run(r, start, stop)
        out = np.array(r, dtype=np.float64)
        self._elo_cache[end] = out
        if len(self._elo_cache) > self.cache_size:
            self._elo_cache.popitem(last=False)
        return out

    def pre_match_elo(self) -> np.ndarray:
        """(n, 2) Elo of (home, away) frozen at the START of each match date — one chronological pass."""
        if self._pre_match_elo is not None:
            return self._pre_match_elo
        n = len(self.d)
        r = [1500.0] * len(self.teams)
        pre = np.zeros((n, 2))
        d_list = self.d.tolist()
        i = 0
        while i < n:
            j = i
            while j < n and d_list[j] == d_list[i]:
                j += 1
            for k_idx in range(i, j):
                pre[k_idx, 0] = r[self._l_hi[k_idx]]
                pre[k_idx, 1] = r[self._l_ai[k_idx]]
            self._elo_run(r, i, j)
            i = j
        self._pre_match_elo = pre
        return pre

    # ------------------------------------------------------------------ GLM
    def glm_before(self, as_of: date | datetime | str, theta0: np.ndarray | None = None) -> InternationalGLM:
        """Fit the time-decayed neutral-aware Poisson GLM on matches dated strictly before `as_of`."""
        end = _to_date(as_of).toordinal()
        hit = self._glm_cache.get(end)
        if hit is not None:
            self._glm_cache.move_to_end(end)
            return hit
        cfg = self.config
        sel = np.where((self.d < end) & (self.d >= end - int(cfg.glm_window_days)))[0]
        n_t = len(self.teams)
        hi, ai = self.hi[sel], self.ai[sel]
        yh, ya = self.yh[sel], self.ya[sel]
        hm = 1.0 - self.neutral[sel]
        w = np.power(0.5, (end - self.d[sel]) / float(cfg.glm_half_life_days)) * np.where(
            self.friendly[sel], float(cfg.glm_friendly_weight), 1.0
        )
        tau = float(cfg.glm_l2_tau)

        def _loss(th: np.ndarray) -> tuple[float, np.ndarray]:
            att, dfn = th[:n_t], th[n_t : 2 * n_t]
            h_h, h_a, b = th[2 * n_t], th[2 * n_t + 1], th[2 * n_t + 2]
            eh = np.clip(b + att[hi] + dfn[ai] + h_h * hm, -5.0, 3.0)
            ea = np.clip(b + att[ai] + dfn[hi] + h_a * hm, -5.0, 3.0)
            lh, la = np.exp(eh), np.exp(ea)
            loss = float(np.sum(w * (lh - yh * eh + la - ya * ea))) + 0.5 * tau * float(att @ att + dfn @ dfn)
            rh, ra = w * (lh - yh), w * (la - ya)
            g = np.empty_like(th)
            g[:n_t] = np.bincount(hi, rh, n_t) + np.bincount(ai, ra, n_t) + tau * att
            g[n_t : 2 * n_t] = np.bincount(ai, rh, n_t) + np.bincount(hi, ra, n_t) + tau * dfn
            g[2 * n_t] = float(np.sum(rh * hm))
            g[2 * n_t + 1] = float(np.sum(ra * hm))
            g[2 * n_t + 2] = float(np.sum(rh) + np.sum(ra))
            return loss, g

        # Warm-start only from a fit on EARLIER data: a later fit's optimum would carry post-cutoff information into
        # this one through the optimiser's stopping point (caught by tests/test_leakage_canaries.py).
        if theta0 is None and self._glm_cache:
            earlier = [k for k in self._glm_cache if k <= end]
            if earlier:
                theta0 = self._glm_cache[max(earlier)].theta
        if theta0 is None:
            theta0 = np.zeros(2 * n_t + 3)
            theta0[2 * n_t] = 0.2
            theta0[2 * n_t + 1] = -0.1
            theta0[2 * n_t + 2] = math.log(1.3)
        th = minimize(
            _loss, theta0, jac=True, method="L-BFGS-B", options={"maxiter": 6000, "ftol": 1e-12, "gtol": 1e-8}
        ).x
        fit = InternationalGLM(
            att=th[:n_t],
            dfn=th[n_t : 2 * n_t],
            home_h=float(th[2 * n_t]),
            home_a=float(th[2 * n_t + 1]),
            intercept=float(th[2 * n_t + 2]),
            theta=th,
            n_in_window=np.bincount(hi, minlength=n_t) + np.bincount(ai, minlength=n_t),
        )
        self._glm_cache[end] = fit
        if len(self._glm_cache) > self.cache_size:
            self._glm_cache.popitem(last=False)
        return fit

    # ------------------------------------------------------------------ fixtures & prediction
    def find_fixture(self, home: str, away: str, on_date: date | datetime | str, tol_days: int = 1) -> tuple[int, bool] | None:
        """Locate a played fixture -> (row index, same orientation as given)."""
        h, a = self.resolve(home), self.resolve(away)
        if h is None or a is None:
            return None
        hi_i, ai_i = self.tidx[h], self.tidx[a]
        d0 = _to_date(on_date).toordinal()
        lo = int(np.searchsorted(self.d, d0 - tol_days, side="left"))
        hi_end = int(np.searchsorted(self.d, d0 + tol_days, side="right"))
        for k_idx in range(lo, hi_end):
            if self.hi[k_idx] == hi_i and self.ai[k_idx] == ai_i:
                return k_idx, True
            if self.hi[k_idx] == ai_i and self.ai[k_idx] == hi_i:
                return k_idx, False
        return None

    def fixture_context(
        self, home: str, away: str, on_date: date | datetime | str
    ) -> tuple[date, HostSide | Literal["unknown"]]:
        """Leak-safe rating cutoff and venue for a (possibly already played) fixture.

        Feeds disagree on the calendar date by ±1 day (time zones: e.g. Copa América 2024 evening kick-offs in the
        US are dated one day earlier in the results dataset than in StatsBomb). The cutoff is therefore the EARLIER of
        `on_date` and the dataset's own date for this fixture, so a match can never leak into its own prior.
        Venue: 'home' / 'away' (which listed side is at home), None (neutral) or 'unknown' if the fixture is absent.
        """
        d0 = _to_date(on_date)
        found = self.find_fixture(home, away, d0)
        if found is None:
            return d0, "unknown"
        k_idx, same = found
        cutoff = min(d0, date.fromordinal(int(self.d[k_idx])))
        if self.neutral[k_idx]:
            return cutoff, None
        return cutoff, ("home" if same else "away")

    def predict_lambdas(
        self,
        home: str,
        away: str,
        as_of: date | datetime | str,
        host: HostSide = None,
        major: bool = False,
    ) -> tuple[float, float] | None:
        """Pre-match (λ_H, λ_A) using results strictly before `as_of`.

        `host`: which listed side plays at its home ground ('home' / 'away'), or None for a neutral venue.
        """
        h, a = self.resolve(home), self.resolve(away)
        if h is None or a is None or h == a:
            return None
        if host == "away":
            swapped = self.predict_lambdas(away, home, as_of, host="home", major=major)
            return None if swapped is None else (swapped[1], swapped[0])
        hi_i, ai_i = self.tidx[h], self.tidx[a]
        glm = self.glm_before(as_of)
        if min(int(glm.n_in_window[hi_i]), int(glm.n_in_window[ai_i])) < int(self.config.min_matches):
            return None
        hm = 1.0 if host == "home" else 0.0
        lg_h = math.exp(glm.intercept + glm.att[hi_i] + glm.dfn[ai_i] + glm.home_h * hm)
        lg_a = math.exp(glm.intercept + glm.att[ai_i] + glm.dfn[hi_i] + glm.home_a * hm)
        elo = self.elo_before(as_of)
        le_h, le_a = elo_lambdas(self.config.elo_lambda_coefs, (elo[hi_i] - elo[ai_i]) / 400.0, hm, 1.0 if major else 0.0)
        w = float(self.config.blend_w_glm)
        lam_h = math.exp(w * math.log(lg_h) + (1.0 - w) * math.log(float(le_h)))
        lam_a = math.exp(w * math.log(lg_a) + (1.0 - w) * math.log(float(le_a)))
        return (
            lam_h,
            lam_a,
        )

    def with_config(self, config: InternationalPriorConfig) -> InternationalRatingsIndex:
        return InternationalRatingsIndex(self.results, config=config, cache_size=self.cache_size)


def fit_elo_lambda_coefs(
    index: InternationalRatingsIndex,
    start: date | str,
    end: date | str,
    exclude_friendlies: bool = True,
) -> tuple[float, ...]:
    """Poisson-MLE fit of the Elo -> (λ_H, λ_A) link on matches in [start, end) using day-frozen pre-match Elo."""
    s_ord, e_ord = _to_date(start).toordinal(), _to_date(end).toordinal()
    m = (index.d >= s_ord) & (index.d < e_ord)
    if exclude_friendlies:
        m &= ~index.friendly
    sel = np.where(m)[0]
    pre = index.pre_match_elo()
    dr = (pre[sel, 0] - pre[sel, 1]) / 400.0
    hm = 1.0 - index.neutral[sel]
    mj = index.major[sel]
    yh, ya = index.yh[sel], index.ya[sel]

    def _nll(c: np.ndarray) -> float:
        lh, la = elo_lambdas(c, dr, hm, mj)
        return float(np.sum(lh - yh * np.log(lh) + la - ya * np.log(la)))

    c0 = np.array(index.config.elo_lambda_coefs, dtype=np.float64)
    res = minimize(_nll, c0, method="BFGS")
    return tuple(round(float(v), 4) for v in res.x)

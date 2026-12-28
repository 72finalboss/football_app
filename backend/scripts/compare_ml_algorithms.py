#!/usr/bin/env python
"""Compare machine-learning algorithms for pre-match 1X2 (home win / draw / away win) prediction.

Every algorithm sees the same matches, the same leak-free features and the same split, so the scores differ only
because of the learning algorithm.

Data: football-data.co.uk results of the 22 main European divisions, already cached by fit_and_backtest.py (this
script downloads nothing). European cup results only feed the club Elo, exactly as in the app.

Features of a match use ONLY matches played on earlier dates:
  * the app's club Elo (pre-match, home minus away, and the pair's mean level),
  * rolling form of each side: goals for / against and points over the last 5 and last 20 league matches, shots and
    shots on target for / against over the last 20, goals / points at this venue over the last 10, matches played,
    matches played this season, days since the previous match and promotion / relegation since last season,
  * the division's previous-season home goals, away goals and draw rate.
Bookmaker odds are never a feature: closing-odds probabilities are reported only as an outside reference.

Protocol (no test-period data is used for any choice):
  hyper-parameters: train on 2005/06-2013/14, pick by log-loss on 2014/15-2015/16
  test: every season 2016/17-2025/26 is predicted by a model refit on all earlier seasons (expanding window)
The "app prior" competitor is the app's own pre-match club prior (Elo x time-decayed Poisson GLM, Dixon-Coles),
refit weekly on earlier matches; it is scored on the same rows.

Usage:  python scripts/compare_ml_algorithms.py   (writes reports/ml_algorithm_comparison.json)
"""

from __future__ import annotations

import csv
import gc
import hashlib
import io
import json
import math
import os
import sys
import time
from collections import defaultdict, deque
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import fit_and_backtest as fb  # noqa: E402

from app.engine import inplay_model  # noqa: E402
from app.engine.club_ratings import (  # noqa: E402
    MAIN_DIVISIONS,
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    _parse_fd_date,
    resolve_cup_fixtures,
    team_id,
)
from app.engine.fitted_params import FITTED_PARAMS_PATH, FittedParams, get_fitted_params  # noqa: E402
from app.services.prematch_prior import load_club_aliases  # noqa: E402

REPORT_OUT = ROOT_DIR / "reports" / "ml_algorithm_comparison.json"
# resumability: the feature matrix (slowest step) and the test probabilities of finished models are cached
FEATURE_CACHE = fb.CACHE_DIR / "ml_features.npz"
CHECKPOINT = fb.CACHE_DIR / "ml_checkpoint.npz"
N_JOBS = max(1, min(4, os.cpu_count() or 1))  # bounded parallelism keeps peak memory low
TRAIN_START = date(2005, 7, 1)  # 8 seasons after the first football-data season: Elo has converged
VAL_START = date(2014, 7, 1)
TEST_START = fb.CLUB_FRESH_TEST_START  # 2016-07-01, the app's untouched fresh-test window
TEST_END = fb.CLUB_FRESH_TEST_END  # 2026-07-01
SHORT_FORM, LONG_FORM, VENUE_FORM = 5, 20, 10  # "last 5 / last 20 / last 10 at this venue" form-table windows
MIN_HISTORY = SHORT_FORM  # both clubs need a full short-form window
SEED = 20260701
CLASSES = ("home_win", "draw", "away_win")


def season_of(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


# --------------------------------------------------------------------------------------------------- data


def cached_main_division_files() -> list[tuple[str, Path]]:
    return [
        (div, fb._fd_cache_path(div, y))
        for div in MAIN_DIVISIONS
        for y in range(fb.FD_FIRST_SEASON, fb.FD_LAST_SEASON + 1)
        if fb._fd_cache_path(div, y).exists()
    ]


def load_extra_columns(
    files: list[tuple[str, Path]] | None = None,
) -> dict[tuple[int, str, str], tuple[float, float, float, float, tuple[float, float, float] | None]]:
    """(date, home id, away id) -> (home shots, away shots, home SoT, away SoT, closing-odds probabilities or None)
    from football-data.co.uk CSVs (default: the cached main-division season files)."""
    out: dict[tuple[int, str, str], tuple[float, float, float, float, tuple[float, float, float] | None]] = {}

    def num(r: dict[str, str], key: str) -> float:
        try:
            return float(r.get(key) or "nan")
        except ValueError:
            return math.nan

    odds_sets = (("PSCH", "PSCD", "PSCA"), ("PSH", "PSD", "PSA"), ("AvgCH", "AvgCD", "AvgCA"), ("AvgH", "AvgD", "AvgA"), ("BbAvH", "BbAvD", "BbAvA"))
    for div, path in cached_main_division_files() if files is None else files:
        for r in csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8", errors="replace").lstrip("\ufeff"))):
            home = (r.get("HomeTeam") or r.get("Home") or "").strip()
            away = (r.get("AwayTeam") or r.get("Away") or "").strip()
            d = _parse_fd_date(r.get("Date") or "")
            if not home or not away or d is None:
                continue
            probs = None
            for keys in odds_sets:  # Pinnacle closing first, then market averages
                o = [num(r, k) for k in keys]
                if all(v > 1.0 for v in o):
                    inv = np.array([1.0 / v for v in o])
                    probs = tuple((inv / inv.sum()).tolist())  # proportional overround removal
                    break
            sh, sa, th, ta = num(r, "HS"), num(r, "AS"), num(r, "HST"), num(r, "AST")
            if not math.isnan(sh + sa + th + ta) and (th > sh or ta > sa):
                th = ta = math.nan  # more on target than total: drop the on-target counts, as parse_football_data_csv does
            out[(d.toordinal(), team_id(div, home), team_id(div, away))] = (sh, sa, th, ta, probs)
    return out


def build_index(
    extra_results: list[ClubResult] | None = None, refit_step_days: int | None = 7
) -> tuple[ClubRatingsIndex, FittedParams]:
    """The app's club index (domestic history + European cups, calibrated config and learned aliases), optionally
    with extra results appended. refit_step_days=None keeps the app's own GLM refit step."""
    cal = get_fitted_params()
    aliases = load_club_aliases()  # learned by the last fit_and_backtest.py run
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:  # cache hits only after a pipeline run
        club_results = fb.ensure_cached_football_data(client)
        cup_fixtures = fb.ensure_openfootball_cups(client)
    cups, _ = resolve_cup_fixtures(ClubRatingsIndex(club_results, aliases=aliases), cup_fixtures)
    cfg = ClubPriorConfig.from_fitted(cal.club_prior)
    if refit_step_days is not None:
        cfg = replace(cfg, glm_refit_step_days=refit_step_days)
    idx = ClubRatingsIndex(club_results + cups + list(extra_results or []), config=cfg, aliases=aliases)
    return idx, cal


# ----------------------------------------------------------------------------------------------- features

FEATURE_NAMES: list[str] = (
    [
        f"{side}_{f}"
        for side in ("home", "away")
        for f in (
            "gf5", "ga5", "pts5", "gf20", "ga20", "pts20", "shots20_for", "shots20_against", "sot20_for",
            "sot20_against", "venue_gf10", "venue_ga10", "venue_pts10", "log_matches", "season_matches",
            "log_rest_days", "tier_change",
        )
    ]
    + ["elo_diff", "elo_level", "div_prev_home_goals", "div_prev_away_goals", "div_prev_draw_rate"]
)
STACK_NAMES = ["app_log_lambda_home", "app_log_lambda_away"]


def _mean(vals: list[float]) -> float:
    vals = [v for v in vals if not math.isnan(v)]
    return float(np.mean(vals)) if vals else math.nan


def build_features(
    idx: ClubRatingsIndex, extra: dict, start: date | None = None, end: date | None = None
) -> dict[str, np.ndarray]:
    """One chronological pass; a date's matches are featurised before any of them updates the state."""
    pre = idx.pre_match_elo()
    tier = {d: MAIN_DIVISIONS[d][1] for d in MAIN_DIVISIONS}
    hist: dict[int, deque] = defaultdict(lambda: deque(maxlen=LONG_FORM))
    venue: dict[tuple[int, str], deque] = defaultdict(lambda: deque(maxlen=VENUE_FORM))
    n_total: dict[int, int] = defaultdict(int)
    last_day: dict[int, int] = {}
    season_n: dict[tuple[int, int], int] = defaultdict(int)
    season_tier: dict[tuple[int, int], int] = {}
    div_season: dict[tuple[str, int], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])  # hg, ag, draws, n
    lo, hi_ = (start or TRAIN_START).toordinal(), (end or TEST_END).toordinal()

    rows, feats, y, yh, ya, days, odds = [], [], [], [], [], [], []
    d_list = idx.d.tolist()
    n = len(d_list)
    i = 0
    while i < n:
        j = i
        while j < n and d_list[j] == d_list[i]:
            j += 1
        day = d_list[i]
        dd = date.fromordinal(day)
        s = season_of(dd)
        # 1) features for the day's main-division league matches
        if lo <= day < hi_:
            for k in range(i, j):
                if idx.cup_row[k]:
                    continue
                div = idx.divisions[int(idx.di[k])]
                if div not in MAIN_DIVISIONS:
                    continue
                h, a = int(idx.hi[k]), int(idx.ai[k])
                if n_total[h] < MIN_HISTORY or n_total[a] < MIN_HISTORY:
                    continue
                f: list[float] = []
                for t, vkey in ((h, "H"), (a, "A")):
                    hh = list(hist[t])
                    h5 = hh[-SHORT_FORM:]
                    vv = list(venue[(t, vkey)])
                    prev_tier = season_tier.get((t, s - 1))
                    f += [
                        _mean([x[0] for x in h5]), _mean([x[1] for x in h5]), _mean([x[2] for x in h5]),
                        _mean([x[0] for x in hh]), _mean([x[1] for x in hh]), _mean([x[2] for x in hh]),
                        _mean([x[3] for x in hh]), _mean([x[4] for x in hh]), _mean([x[5] for x in hh]),
                        _mean([x[6] for x in hh]),
                        _mean([x[0] for x in vv]), _mean([x[1] for x in vv]), _mean([x[2] for x in vv]),
                        math.log1p(n_total[t]), float(season_n[(t, s)]),
                        math.log1p(day - last_day[t]) if t in last_day else math.nan,
                        float(prev_tier - tier[div]) if prev_tier is not None else math.nan,
                    ]
                prev = div_season.get((div, s - 1))
                f += [
                    (pre[k, 0] - pre[k, 1]) / 400.0,
                    (0.5 * (pre[k, 0] + pre[k, 1]) - 1500.0) / 400.0,
                    prev[0] / prev[3] if prev else math.nan,
                    prev[1] / prev[3] if prev else math.nan,
                    prev[2] / prev[3] if prev else math.nan,
                ]
                ex = extra.get((day, idx.teams[h], idx.teams[a]))
                rows.append(k)
                feats.append(f)
                gh, ga = int(idx.yh[k]), int(idx.ya[k])
                yh.append(gh)
                ya.append(ga)
                y.append(0 if gh > ga else (1 if gh == ga else 2))
                days.append(day)
                odds.append(ex[4] if ex is not None and ex[4] is not None else (math.nan,) * 3)
        # 2) update every club's state with the day's results
        for k in range(i, j):
            h, a = int(idx.hi[k]), int(idx.ai[k])
            last_day[h] = last_day[a] = day
            if idx.cup_row[k]:
                continue  # cup games count for rest days (and Elo), form tables are league-only
            div = idx.divisions[int(idx.di[k])]
            gh, ga = float(idx.yh[k]), float(idx.ya[k])
            ex = extra.get((day, idx.teams[h], idx.teams[a]))
            sh, sa, th, ta = ex[:4] if ex is not None else (math.nan,) * 4
            ph = 3.0 if gh > ga else (1.0 if gh == ga else 0.0)
            pa = 3.0 if ga > gh else (1.0 if gh == ga else 0.0)
            hist[h].append((gh, ga, ph, sh, sa, th, ta))
            hist[a].append((ga, gh, pa, sa, sh, ta, th))
            venue[(h, "H")].append((gh, ga, ph))
            venue[(a, "A")].append((ga, gh, pa))
            for t in (h, a):
                n_total[t] += 1
                season_n[(t, s)] += 1
                if div in tier:
                    season_tier[(t, s)] = tier[div]
            acc = div_season[(div, s)]
            acc[0] += gh
            acc[1] += ga
            acc[2] += float(gh == ga)
            acc[3] += 1.0
        i = j

    rows_a = np.array(rows, dtype=np.int64)
    # the app's own pre-match prior on the same rows (the predict_ids formula: shot form and short-term adjustments)
    log_lh, log_la, n_min = fb.club_prior_log_lambdas(idx, rows_a)
    keep = n_min >= idx.config.min_matches  # the app's rating threshold (fitted)
    return {
        "X": np.array(feats, dtype=np.float64)[keep],
        "stack": np.stack([log_lh, log_la], axis=1)[keep],
        "y": np.array(y, dtype=np.int64)[keep],
        "yh": np.array(yh, dtype=np.float64)[keep],
        "ya": np.array(ya, dtype=np.float64)[keep],
        "day": np.array(days, dtype=np.int64)[keep],
        "odds": np.array(odds, dtype=np.float64)[keep],
        "division": np.array([idx.divisions[int(idx.di[k])] for k in rows_a], dtype=str)[keep],
    }


# ------------------------------------------------------------------------------------------------ metrics


def score(p: np.ndarray, y: np.ndarray) -> dict[str, float]:
    p = np.clip(p, 1e-12, 1.0)
    p = p / p.sum(axis=1, keepdims=True)
    oh = np.eye(3)[y]
    cp, co = np.cumsum(p, axis=1), np.cumsum(oh, axis=1)
    pred = p.argmax(axis=1)
    return {
        "log_loss": round(float(-np.mean(np.log(p[np.arange(len(y)), y]))), 5),
        "brier": round(float(np.mean(((p - oh) ** 2).sum(axis=1))), 5),
        "rps": round(float(np.mean(((cp[:, :2] - co[:, :2]) ** 2).sum(axis=1) / 2.0)), 5),
        "accuracy": round(float(np.mean(pred == y)), 4),
        "draws_called": round(float(np.mean(pred == 1)), 4),
        "mean_p_draw": round(float(p[:, 1].mean()), 4),
    }


def paired_ll_diff(p_model: np.ndarray, p_ref: np.ndarray, y: np.ndarray, cluster: np.ndarray) -> dict[str, float]:
    """Mean per-match log-loss gain of the model over the reference (positive = better), with a cluster-robust SE
    (clusters = match days, so same-day matches are not treated as independent)."""
    r = np.arange(len(y))
    d = -np.log(np.clip(p_ref[r, y], 1e-12, 1)) + np.log(np.clip(p_model[r, y], 1e-12, 1))
    m = float(d.mean())
    _, inv = np.unique(cluster, return_inverse=True)
    sums = np.bincount(inv, weights=d - m)
    se = float(math.sqrt((sums**2).sum()) / len(d))
    return {"log_loss_gain": round(m, 5), "se": round(se, 5), "z": round(m / se, 2) if se > 0 else 0.0}


# ------------------------------------------------------------------------------------------------- models


def _prep():
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    # missing shots (older / lower divisions) -> median + an explicit "was missing" indicator column
    return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler())


class OrderedLogit:
    """Proportional-odds model for the ordered outcome away win < draw < home win (maximum likelihood)."""

    def fit(self, X: np.ndarray, y: np.ndarray, **_: Any) -> OrderedLogit:
        self.prep = _prep().fit(X)
        Z = self.prep.transform(X)
        yo = 2 - y  # 0 = away win, 1 = draw, 2 = home win
        nf = Z.shape[1]

        def nll(theta: np.ndarray) -> tuple[float, np.ndarray]:
            b, t0, ld = theta[:nf], theta[nf], theta[nf + 1]
            t1 = t0 + math.exp(ld)
            s = Z @ b
            f0, f1 = expit(t0 - s), expit(t1 - s)
            g0, g1 = f0 * (1 - f0), f1 * (1 - f1)
            p = np.where(yo == 0, f0, np.where(yo == 1, f1 - f0, 1 - f1))
            p = np.maximum(p, 1e-12)
            d0 = np.where(yo == 0, g0 / p, np.where(yo == 1, -g0 / p, 0.0))  # d log p / d a0
            d1 = np.where(yo == 0, 0.0, np.where(yo == 1, g1 / p, -g1 / p))  # d log p / d a1
            grad_b = Z.T @ (d0 + d1)  # a = t - s  ->  d/ds = -(d0 + d1); negated for the NLL
            gt0 = -(d0 + d1).sum()
            gld = -(d1.sum()) * math.exp(ld)
            return float(-np.log(p).sum()), np.concatenate([grad_b, [gt0, gld]])

        x0 = np.zeros(nf + 2)
        x0[nf], x0[nf + 1] = -0.5, 0.0
        self.theta = minimize(nll, x0, jac=True, method="L-BFGS-B").x
        self.nf = nf
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        Z = self.prep.transform(X)
        b, t0, ld = self.theta[: self.nf], self.theta[self.nf], self.theta[self.nf + 1]
        s = Z @ b
        f0, f1 = expit(t0 - s), expit(t0 + math.exp(ld) - s)
        return np.stack([1 - f1, f1 - f0, f0], axis=1)  # home, draw, away


class PoissonGoals:
    """Two Poisson regressions (home goals, away goals) on the features -> Dixon-Coles 1X2 probabilities."""

    def __init__(self, alpha: float, rho: float) -> None:
        self.alpha, self.rho = alpha, rho

    def fit(self, X: np.ndarray, y: np.ndarray, yh: np.ndarray, ya: np.ndarray, **_: Any) -> PoissonGoals:
        from sklearn.linear_model import PoissonRegressor

        self.prep = _prep().fit(X)
        Z = self.prep.transform(X)
        self.mh = PoissonRegressor(alpha=self.alpha, max_iter=1000).fit(Z, yh)
        self.ma = PoissonRegressor(alpha=self.alpha, max_iter=1000).fit(Z, ya)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        Z = self.prep.transform(X)
        return inplay_model.kickoff_outcome_probs(self.mh.predict(Z), self.ma.predict(Z), self.rho)


class SklearnClassifier:
    def __init__(self, make, scale: bool = True) -> None:
        self.make, self.scale = make, scale

    def fit(self, X: np.ndarray, y: np.ndarray, **_: Any) -> SklearnClassifier:
        from sklearn.pipeline import make_pipeline

        self.model = make_pipeline(_prep(), self.make()) if self.scale else self.make()
        self.model.fit(X, y)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        return self.model.predict_proba(X)


class KNN:
    """k nearest past matches; class shares with add-one (Laplace) smoothing so no outcome gets probability 0."""

    def __init__(self, k: int) -> None:
        self.k = k

    def fit(self, X: np.ndarray, y: np.ndarray, **_: Any) -> KNN:
        from sklearn.neighbors import KNeighborsClassifier

        self.prep = _prep().fit(X)
        self.m = KNeighborsClassifier(n_neighbors=self.k, n_jobs=N_JOBS).fit(self.prep.transform(X), y)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        counts = self.m.predict_proba(self.prep.transform(X)) * self.k
        return (counts + 1.0) / (self.k + 3.0)


class XGB:
    def __init__(self, depth: int, n_rounds: int | None = None) -> None:
        self.depth, self.n_rounds = depth, n_rounds

    def _params(self) -> dict[str, Any]:
        return {"objective": "multi:softprob", "num_class": 3, "eta": 0.05, "max_depth": self.depth,
                "eval_metric": "mlogloss", "seed": SEED, "nthread": N_JOBS, "tree_method": "hist"}

    def fit(self, X, y, X_val=None, y_val=None, **_: Any) -> XGB:
        import xgboost as xgb

        dtr = xgb.DMatrix(X, label=y)
        if self.n_rounds is None:  # tuning run: early stopping on the validation seasons
            dv = xgb.DMatrix(X_val, label=y_val)
            self.booster = xgb.train(self._params(), dtr, 3000, evals=[(dv, "val")], early_stopping_rounds=100, verbose_eval=False)
            self.n_rounds = int(self.booster.best_iteration) + 1
        else:
            self.booster = xgb.train(self._params(), dtr, self.n_rounds)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        import xgboost as xgb

        return self.booster.predict(xgb.DMatrix(X), iteration_range=(0, self.n_rounds))


def model_grid(rho: float) -> dict[str, tuple[str, list[tuple[str, Any]]]]:
    """name -> (family description, [(hyper-parameter label, factory)])."""
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.naive_bayes import GaussianNB
    from sklearn.neural_network import MLPClassifier

    return {
        "multinomial_logistic": ("linear, discriminative", [
            (f"C={c:g}", (lambda c=c: SklearnClassifier(lambda: LogisticRegression(C=c, max_iter=2000)))) for c in (0.01, 0.1, 1.0)
        ]),
        "ordered_logit": ("linear, ordinal", [("mle", lambda: OrderedLogit())]),
        "poisson_regression_dc": ("linear, goal-count (Poisson) + Dixon-Coles", [
            (f"alpha={a:g}", (lambda a=a: PoissonGoals(a, rho))) for a in (1e-4, 1e-2, 1.0)
        ]),
        "gaussian_naive_bayes": ("generative, independence assumption", [
            ("default", lambda: SklearnClassifier(lambda: GaussianNB()))
        ]),
        "k_nearest_neighbours": ("instance-based", [(f"k={k}", (lambda k=k: KNN(k))) for k in (100, 300, 1000)]),
        "random_forest": ("bagged trees", [
            (f"min_leaf={m}", (lambda m=m: SklearnClassifier(lambda: RandomForestClassifier(
                n_estimators=300, min_samples_leaf=m, max_features="sqrt", n_jobs=N_JOBS, random_state=SEED))))
            for m in (25, 100, 400)
        ]),
        "xgboost": ("boosted trees", [(f"depth={d}", (lambda d=d: XGB(d))) for d in (2, 3, 5)]),
        "mlp_neural_net": ("neural network (64-32, ReLU)", [
            (f"alpha={a:g}", (lambda a=a: SklearnClassifier(lambda: MLPClassifier(
                hidden_layer_sizes=(64, 32), alpha=a, early_stopping=True, max_iter=300, random_state=SEED))))
            for a in (1e-4, 1e-2, 1.0)
        ]),
    }


# --------------------------------------------------------------------------------------------------- main


def load_or_build_features() -> tuple[dict[str, np.ndarray], FittedParams, str]:
    """Feature matrix for every candidate match, cached on disk under a key of the calibration + feature design."""
    cal_bytes = FITTED_PARAMS_PATH.read_bytes()
    design = [FEATURE_NAMES, TRAIN_START.isoformat(), TEST_END.isoformat(), MIN_HISTORY, SHORT_FORM, LONG_FORM, VENUE_FORM,
              "app-prior=predict_ids-formula-v4",  # bump when the app-prior column's formula changes
              "shots=inconsistent-on-target-dropped"]
    key = hashlib.sha1(cal_bytes + json.dumps(design).encode("utf-8")).hexdigest()
    cal = FittedParams.model_validate(json.loads(cal_bytes))
    if FEATURE_CACHE.exists():
        with np.load(FEATURE_CACHE, allow_pickle=False) as z:
            if str(z["key"]) == key:
                print(f"  features loaded from {FEATURE_CACHE.name}", flush=True)
                return {k: z[k] for k in z.files if k != "key"}, cal, key
    print("Loading cached results and building the app's club index ...", flush=True)
    idx, _ = build_index()
    extra = load_extra_columns()
    print(f"  {len(idx.d):,} results, {len(extra):,} main-division rows with shots / odds columns", flush=True)
    t0 = time.time()
    data = build_features(idx, extra)
    del idx, extra
    gc.collect()
    print(f"  features for {len(data['y']):,} matches in {time.time() - t0:.0f}s", flush=True)
    np.savez(FEATURE_CACHE, key=np.array(key), **data)
    return data, cal, key


def main() -> None:
    t_all = time.time()
    data, cal, key = load_or_build_features()
    rho = cal.dixon_coles_rho

    X, S, y, yh, ya, day = data["X"], data["stack"], data["y"], data["yh"], data["ya"], data["day"]
    seasons = np.array([season_of(date.fromordinal(int(d))) for d in day])
    app_p = inplay_model.kickoff_outcome_probs(np.exp(S[:, 0]), np.exp(S[:, 1]), rho)
    tr = seasons < VAL_START.year
    va = (seasons >= VAL_START.year) & (seasons < TEST_START.year)
    te = seasons >= TEST_START.year
    test_seasons = sorted(set(seasons[te].tolist()))
    print(f"  train {tr.sum():,} | validation {va.sum():,} | test {te.sum():,} ({test_seasons[0]}/{test_seasons[-1] + 1})", flush=True)

    feature_sets = {"form_elo": X, "stacked_on_app_prior": np.hstack([X, S])}
    grid = model_grid(rho)
    runs: list[tuple[str, str, str, list]] = [(name, "form_elo", desc, opts) for name, (desc, opts) in grid.items()]
    runs += [(f"{name}+app_prior", "stacked_on_app_prior", grid[name][0] + ", stacked", grid[name][1])
             for name in ("multinomial_logistic", "xgboost")]

    report: dict[str, Any] = {
        "protocol": {
            "train": [TRAIN_START.isoformat(), VAL_START.isoformat()],
            "validation": [VAL_START.isoformat(), TEST_START.isoformat()],
            "test": [TEST_START.isoformat(), TEST_END.isoformat()],
            "test_refit": "expanding window, refit before every season",
            "divisions": sorted(MAIN_DIVISIONS),
            "n_train": int(tr.sum()), "n_validation": int(va.sum()), "n_test": int(te.sum()),
            "features": FEATURE_NAMES, "stacked_extra_features": STACK_NAMES,
            "dixon_coles_rho": rho,
        },
        "feature_key": key,
        "complete": False,
        "models": {},
    }
    base = np.array([np.mean(y[tr] == c) for c in range(3)])
    report["models"]["base_rates"] = {"family": "class frequencies of the training seasons", "test": score(np.tile(base, (te.sum(), 1)), y[te])}
    shot_stat = cal.club_prior.shots.stat
    adj_groups = list(cal.club_prior.adjustments.coefs)
    report["models"]["app_prior"] = {
        "family": "Elo x time-decayed Poisson GLMs on goals"
        + (f" and {'shots on target' if shot_stat == 'sot' else 'shots'}" if shot_stat else "")
        + (f" + {'/'.join(adj_groups)} adjustments" if adj_groups else "")
        + ", Dixon-Coles (the app)",
        "validation": score(app_p[va], y[va]),
        "test": score(app_p[te], y[te]),
    }
    test_probs: dict[str, np.ndarray] = {"app_prior": app_p[te]}
    t = report["models"]["app_prior"]["test"]
    print(f"  {'app_prior':<32} {'(the app)':<22} LL {t['log_loss']:.4f}  Brier {t['brier']:.4f}  RPS {t['rps']:.4f}  "
          f"acc {t['accuracy']:.3f}", flush=True)
    # resume: models finished by an earlier run on the same features
    if CHECKPOINT.exists() and REPORT_OUT.exists():
        old = json.loads(REPORT_OUT.read_text(encoding="utf-8"))
        with np.load(CHECKPOINT, allow_pickle=False) as z:
            if old.get("feature_key") == key and str(z["key"]) == key:
                for name in z.files:
                    if name != "key" and name in old["models"]:
                        report["models"][name] = old["models"][name]
                        test_probs[name] = z[name]
                        print(f"  {name:<32} resumed from checkpoint", flush=True)

    def checkpoint() -> None:
        REPORT_OUT.parent.mkdir(parents=True, exist_ok=True)
        REPORT_OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
        np.savez(CHECKPOINT, key=np.array(key), **{k: v for k, v in test_probs.items() if k != "app_prior"})

    for name, fset, desc, opts in runs:
        if name in test_probs:
            continue
        F = feature_sets[fset]
        t0 = time.time()
        best = None
        val_ll: dict[str, float] = {}
        for label, make in opts:  # hyper-parameters: fit on train, score on validation
            m = make().fit(F[tr], y[tr], yh=yh[tr], ya=ya[tr], X_val=F[va], y_val=y[va])
            ll = score(m.predict_proba(F[va]), y[va])["log_loss"]
            val_ll[label] = ll
            if best is None or ll < best[0]:
                best = (ll, label, make, getattr(m, "n_rounds", None))
        _, label, make, n_rounds = best
        p_te = np.zeros((int(te.sum()), 3))
        te_pos = np.where(te)[0]
        for s in test_seasons:  # expanding-window refit before each test season
            fit_rows = seasons < s
            m = make()
            if isinstance(m, XGB):
                m.n_rounds = n_rounds
            m.fit(F[fit_rows], y[fit_rows], yh=yh[fit_rows], ya=ya[fit_rows])
            sel = seasons[te_pos] == s
            p_te[sel] = m.predict_proba(F[te_pos[sel]])
        entry = {
            "family": desc,
            "features": fset,
            "chosen": label + (f", rounds={n_rounds}" if n_rounds else ""),
            "validation_log_loss": val_ll,
            "test": score(p_te, y[te]),
            "paired_vs_app_prior": paired_ll_diff(p_te, app_p[te], y[te], day[te]),
            "seconds": round(time.time() - t0, 1),
        }
        if isinstance(m, XGB):
            gain = m.booster.get_score(importance_type="gain")
            names = FEATURE_NAMES + (STACK_NAMES if fset != "form_elo" else [])
            entry["top_features_by_gain"] = [
                names[int(k[1:])] for k, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:8]
            ]
        report["models"][name] = entry
        test_probs[name] = p_te
        checkpoint()
        t = entry["test"]
        print(f"  {name:<32} {entry['chosen']:<22} LL {t['log_loss']:.4f}  Brier {t['brier']:.4f}  RPS {t['rps']:.4f}  "
              f"acc {t['accuracy']:.3f}  ({entry['seconds']:.0f}s)", flush=True)

    # per-season log-loss of the app prior and the two strongest learners
    ranked = sorted((k for k in report["models"] if k not in ("base_rates", "app_prior")), key=lambda k: report["models"][k]["test"]["log_loss"])
    yt, st = y[te], seasons[te]
    report["per_season_log_loss"] = {
        k: {f"{s}/{(s + 1) % 100:02d}": round(float(-np.mean(np.log(np.clip(test_probs[k][st == s][np.arange((st == s).sum()), yt[st == s]], 1e-12, 1)))), 4) for s in test_seasons}
        for k in ["app_prior"] + ranked[:2]
    }
    # outside reference: bookmaker closing odds (never a feature), on the test rows that have them
    od = data["odds"][te]
    has = ~np.isnan(od).any(axis=1)
    report["bookmaker_reference"] = {
        "n_matches": int(has.sum()),
        "closing_odds": score(od[has], yt[has]),
        **{k: score(test_probs[k][has], yt[has]) for k in ["app_prior"] + ranked[:3]},
    }
    report["seconds_total"] = round(time.time() - t_all, 1)
    report["complete"] = True
    checkpoint()
    print(f"Wrote {REPORT_OUT} in {report['seconds_total']:.0f}s", flush=True)


if __name__ == "__main__":
    main()

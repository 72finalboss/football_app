"""The refits behind step 6: does each preprocessing choice earn its place, and does the main result survive other choices?

Every variant changes one thing in the project's own logistic regression (same settings, same split) and is refitted
before each test season, as in the comparison. They were run after the choices were made and selected nothing.
"""

from __future__ import annotations

import os
import warnings
from collections import defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from typing import Any

os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")  # read when a worker process loads numpy
import compare_ml_algorithms as cm  # noqa: E402
import numpy as np  # noqa: E402

warnings.filterwarnings("ignore", category=FutureWarning)  # scikit-learn's C -> alpha rename; same fit

C = 0.01  # the setting the comparison chose on validation for both logistic models (checked in step 6)
N = cm.FEATURE_NAMES
SHOTS = [i for i, n in enumerate(N) if "shots20" in n or "sot20" in n]
# one of each pair with |r| > 0.8
TWINS = [N.index(n) for n in ("away_season_matches", "away_log_rest_days", "home_venue_gf10", "home_venue_pts10", "away_venue_ga10", "away_venue_pts10")]

PREPROCESSING: dict[str, str] = {  # variant of the logistic regression on 39 features -> what it changes
    "no_shot_features": "Leave out the 8 shot features",
    "train_on_complete_rows": "Train only on matches with every value",
    "no_missing_flags": 'No "was missing" flags',
    "division_one_hot": "Add the division as 18 yes/no columns",
    "league_relative_shots": "Divide shots by the league's recent average",
    "drop_6_correlated": "Leave out one of each pair with |r| > 0.8",
    "division_median_fill": "Fill missing values with the division's median",
    "mean_fill": "Fill missing values with the mean, not the median",
    "no_scaling": "No scaling",
    "raw_inconsistent_shots": "Keep the impossible on-target counts",
}
# variants of the best model (39 features and the app's two expected-goals values)
ROBUSTNESS: dict[str, str] = {
    "stacked_division_one_hot": "Add the division as 18 yes/no columns",
    "stacked_without_awarded": "Leave the awarded matches out of training",
    "stacked_clean_prior": "Leave out 2010/11 to 2015/16, the seasons the app's own settings were chosen on",
}
MLP_SEEDS = (1, 2)  # besides the reported one


def load() -> dict[str, np.ndarray]:
    with np.load(cm.FEATURE_CACHE) as f:
        data = {k: f[k] for k in f.files if k != "seconds"}
    data["season"] = np.array([cm.season_of(date.fromordinal(int(d))) for d in data["day"]])
    return data


def awarded(data: dict[str, np.ndarray]) -> np.ndarray:
    """Test matches without any bookmaker odds: nearly all are results awarded at the desk, not played."""
    return (data["season"] >= cm.TEST_START.year) & np.isnan(data["odds"]).any(1)


def altered_shots(kind: str, data: dict[str, np.ndarray]) -> np.ndarray:
    """The feature matrix with the shot features rebuilt, by the project's own code, from altered shot counts."""
    extra = cm.load_extra_columns()
    division_of: dict[tuple[int, str, str], str] = {}
    for division, path in cm.cached_main_division_files():
        for row in cm.read_season_file(division, path):
            if (r := row.result) is None:
                continue
            key = (r.match_date.toordinal(), r.home, r.away)
            division_of[key] = division
            if kind == "raw_inconsistent_shots" and row.on_target_dropped:
                sh, sa, th, ta = (float(row.cells[k]) for k in ("HS", "AS", "HST", "AST"))
                extra[key] = (sh, sa, th, ta, extra[key][4])
    if kind == "league_relative_shots":  # by the division's mean over its previous 300 recorded matches, earlier dates only
        recent: dict[str, tuple[deque[float], deque[float]]] = defaultdict(lambda: (deque(maxlen=300), deque(maxlen=300)))
        by_day: dict[int, list[tuple[int, str, str]]] = defaultdict(list)
        for key in extra:
            by_day[key[0]].append(key)
        for day in sorted(by_day):
            counts = {key: extra[key] for key in by_day[day]}
            for key, (sh, sa, th, ta, odds) in counts.items():
                shots, on_target = recent[division_of[key]]
                m = [np.mean(q) if q else np.mean(own) for q, own in ((shots, (sh, sa)), (on_target, (th, ta)))]
                extra[key] = (sh / m[0], sa / m[0], th / m[1], ta / m[1], odds) if min(m) > 0 or np.isnan(m).any() else (np.nan,) * 4 + (odds,)
            for key, (sh, sa, th, ta, _) in counts.items():
                for q, v in zip(recent[division_of[key]], ((sh + sa) / 2, (th + ta) / 2), strict=True):
                    if not np.isnan(v):
                        q.append(v)
    index, _ = cm.build_index()
    # the app's own expected goals take 20 minutes and do not enter this matrix
    cm.fb.club_prior_log_lambdas = lambda _index, rows: (np.zeros(len(rows)), np.zeros(len(rows)), np.full(len(rows), 10**6))
    X = cm.build_features(index, extra)["X"]
    rest = [i for i in range(len(N)) if i not in SHOTS]
    ours, built = np.nan_to_num(data["X"][:, rest], nan=-99), np.nan_to_num(X[:, rest], nan=-99)
    keep, j = np.zeros(len(X), bool), 0
    for row in ours:  # skip the matches the app cannot rate, which the cached matrix leaves out
        while not np.array_equal(row, built[j]):
            j += 1
        keep[j] = True
        j += 1
    return X[keep]


def fill_by_division(A: np.ndarray, B: np.ndarray, da: np.ndarray, db: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Missing values filled with the training median of the match's division (overall median where it has none)."""
    flags = np.isnan(A).any(0)
    fa, fb_ = np.isnan(A)[:, flags].astype(float), np.isnan(B)[:, flags].astype(float)
    A, B = A.copy(), B.copy()
    overall = np.nanmedian(A, 0)
    for d in np.unique(np.concatenate([da, db])):
        a, b = da == d, db == d
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # a column with no value in this division
            m = np.nanmedian(A[a], 0) if a.any() else np.full(A.shape[1], np.nan)
        m = np.where(np.isnan(m), overall, m)
        A[a], B[b] = np.where(np.isnan(A[a]), m, A[a]), np.where(np.isnan(B[b]), m, B[b])
    return np.hstack([A, fa]), np.hstack([B, fb_])


def logistic_variant(name: str) -> tuple[str, np.ndarray, int]:
    """(name, probabilities for every match of the validation and test seasons, rows whose features changed)."""
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    data = load()
    X, y, division, season = data["X"], data["y"], data["division"], data["season"]
    changed = 0
    if name in ("raw_inconsistent_shots", "league_relative_shots"):
        X = altered_shots(name, data)
        changed = int((~((X == data["X"]) | (np.isnan(X) & np.isnan(data["X"])))).any(1).sum())
    if name.startswith("stacked"):
        X = np.hstack([X, data["stack"]])
    if name == "no_shot_features":
        X = np.delete(X, SHOTS, 1)
    if name == "drop_6_correlated":
        X = np.delete(X, TWINS, 1)
    if name == "elo_only":
        X = X[:, [N.index("elo_diff")]]
    if name.endswith("division_one_hot"):
        X = np.hstack([X, (division[:, None] == np.unique(division)[None, :]).astype(float)])
    left_out = np.zeros(len(y), bool)
    if name == "stacked_without_awarded":
        left_out = awarded(data)
    if name == "stacked_clean_prior":
        left_out = (season >= 2010) & (season < 2016)
    if name == "train_on_complete_rows":
        left_out = np.isnan(X).any(1)

    def predict(fit: np.ndarray, to: np.ndarray) -> np.ndarray:
        fit = fit & ~left_out
        A, B = X[fit], X[to]
        if name == "division_median_fill":
            A, B = fill_by_division(A, B, division[fit], division[to])
        steps: list[Any] = [SimpleImputer(strategy="mean" if name == "mean_fill" else "median", add_indicator=name != "no_missing_flags")]
        if name != "no_scaling":
            steps.append(StandardScaler())
        model = LogisticRegression(C=C, max_iter=20000 if name == "no_scaling" else 2000)
        return make_pipeline(*steps, model).fit(A, y[fit]).predict_proba(B)

    P = np.full((len(y), 3), np.nan)
    va = (season >= cm.VAL_START.year) & (season < cm.TEST_START.year)
    if name != "stacked_clean_prior":  # its left-out seasons include validation
        P[va] = predict(season < cm.VAL_START.year, va)
    for s in range(cm.TEST_START.year, cm.TEST_END.year):
        P[season == s] = predict(season < s, season == s)
    return name, P, changed


def mlp_seed(seed: int) -> tuple[str, np.ndarray, int]:
    """The comparison's neural network with another random seed."""
    from sklearn.neural_network import MLPClassifier

    data = load()
    X, y, season = data["X"], data["y"], data["season"]
    P = np.full((len(y), 3), np.nan)
    for s in range(cm.TEST_START.year, cm.TEST_END.year):
        net = cm.SklearnClassifier(lambda: MLPClassifier(hidden_layer_sizes=(64, 32), alpha=1.0, early_stopping=True, max_iter=300, random_state=seed))
        P[season == s] = net.fit(X[season < s], y[season < s]).predict_proba(X[season == s])
    return f"mlp_seed_{seed}", P, 0


def run_all(workers: int = 4) -> dict[str, tuple[np.ndarray, int]]:
    """Every refit: name -> (probabilities, rows with changed features). The slowest start first."""
    names = ["league_relative_shots", "raw_inconsistent_shots", "no_scaling", "submitted", "stacked", "elo_only"]
    names += [n for n in (*PREPROCESSING, *ROBUSTNESS) if n not in names]
    with ProcessPoolExecutor(workers) as pool:
        jobs = [pool.submit(mlp_seed, s) for s in MLP_SEEDS] + [pool.submit(logistic_variant, n) for n in names]
        return {name: (P, changed) for name, P, changed in (j.result() for j in jobs)}

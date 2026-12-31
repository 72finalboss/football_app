"""Step 4: the feature matrix, what every column means, and proof that no row has seen a later result.

The building itself is `compare_ml_algorithms.build_features`. This step checks its output, tests it for time leaks on the
real data, and describes the columns the models get.
"""

from __future__ import annotations

import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from typing import Any, NamedTuple

import compare_ml_algorithms as cm
import numpy as np

from process import charts
from process.common import StepFailed, table, write_report

N = cm.FEATURE_NAMES
ALL = [*N, *cm.STACK_NAMES]


class Column(NamedTuple):
    meaning: str
    low: float  # smallest and largest possible or plausible value; outside it the step stops
    high: float
    missing: str = ""  # when the value is missing; empty: never


LONG_GAP = 200  # days without a match; longer than any summer break
SOLVER = 1e-4  # the app's goals model is fitted by an iterative solver, which stops a hair apart on a shorter club list
NO_SHOTS = "no shots recorded in those matches"
PER_TEAM: dict[str, Column] = {
    "gf5": Column("goals scored per match, last 5 league matches", 0, 10),
    "ga5": Column("goals conceded per match, last 5", 0, 10),
    "pts5": Column("points per match, last 5", 0, 3),
    "gf20": Column("goals scored per match, last 20", 0, 8),
    "ga20": Column("goals conceded per match, last 20", 0, 8),
    "pts20": Column("points per match, last 20", 0, 3),
    "shots20_for": Column("shots per match, last 20", 0, 40, NO_SHOTS),
    "shots20_against": Column("opponents' shots per match, last 20", 0, 40, NO_SHOTS),
    "sot20_for": Column("shots on target per match, last 20", 0, 25, NO_SHOTS),
    "sot20_against": Column("opponents' shots on target per match, last 20", 0, 25, NO_SHOTS),
    "venue_gf10": Column("goals scored per match, last 10 at this venue type (home or away)", 0, 10),
    "venue_ga10": Column("goals conceded per match, last 10 at this venue type", 0, 10),
    "venue_pts10": Column("points per match, last 10 at this venue type", 0, 3),
    "log_matches": Column("log(1 + league matches in the data)", math.log1p(cm.MIN_HISTORY), math.log1p(2000)),
    "season_matches": Column("league matches played this season", 0, 60),
    "log_rest_days": Column("log(1 + days since the last match, cups included)", math.log1p(1), math.log1p(9000)),
    "tier_change": Column("last season's level minus this one's: 1 = promoted, -1 = relegated", -2, 2, "not in one of the 18 divisions last season"),
}
PER_MATCH: dict[str, Column] = {
    "elo_diff": Column("home Elo minus away Elo, divided by 400", -3, 3),
    "elo_level": Column("average Elo of the two teams minus 1500, divided by 400", -2, 2),
    "div_prev_home_goals": Column("the division's home goals per match, last season", 0.8, 2.5, "no earlier season of this division"),
    "div_prev_away_goals": Column("the division's away goals per match, last season", 0.5, 2.0, "no earlier season of this division"),
    "div_prev_draw_rate": Column("the division's share of draws, last season", 0.1, 0.45, "no earlier season of this division"),
    "app_log_lambda_home": Column("log of the home goals the app's own model expects (2 stacked models only)", -3, 2.5),
    "app_log_lambda_away": Column("log of the away goals the app's own model expects (2 stacked models only)", -3, 2.5),
}


def column(name: str) -> Column:
    side, _, rest = name.partition("_")
    return PER_TEAM[rest] if side in ("home", "away") else PER_MATCH[name]


def out_of_range(M: np.ndarray) -> list[str]:
    """Columns with a value outside their range, or missing where a value must exist."""
    bad = []
    for i, name in enumerate(ALL):
        c, v = column(name), M[:, i]
        if np.isnan(v).any() and not c.missing:
            bad.append(f"{name}: {int(np.isnan(v).sum())} missing values")
        if np.isinf(v).any() or np.nanmin(v) < c.low - 1e-9 or np.nanmax(v) > c.high + 1e-9:
            bad.append(f"{name}: {np.nanmin(v):.3f} to {np.nanmax(v):.3f}, allowed {c.low:.3f} to {c.high:.3f}")
    return bad


# ------------------------------------------------------------------------------------------------------ time leaks


def as_known_on(day: int, results: list[Any], extra: dict[Any, Any]) -> tuple[list[Any], dict[Any, Any]]:
    """The data as it stood on the morning of `day`: later matches removed, that day's scores and shots replaced by nonsense
    (the fixtures themselves must stay, they are the rows to build)."""
    known = []
    for r in results:
        d = r.match_date.toordinal()
        if d < day:
            known.append(r)
        elif d == day:
            known.append(replace(r, home_score=9, away_score=0, home_shots=40, away_shots=0, home_sot=20, away_sot=0))
    nonsense = (40.0, 0.0, 20.0, 0.0, None)
    return known, {k: v if k[0] < day else nonsense for k, v in extra.items() if k[0] <= day}


def rebuild_day(day: int) -> tuple[int, dict[str, np.ndarray]]:
    """The rows of one day, built from nothing but what was known that morning."""
    results, aliases = cm.load_results()
    known, extra = as_known_on(day, results, cm.load_extra_columns())
    return day, cm.build_features(cm.index_of(known, aliases), extra, date.fromordinal(day), date.fromordinal(day + 1))


def compare_day(day: int, built: dict[str, np.ndarray], data: dict[str, np.ndarray]) -> dict[str, Any]:
    """Largest difference between the rows of `day` in the full matrix and those rebuilt from the past alone."""
    rows = data["day"] == day
    if built["X"].shape != data["X"][rows].shape:
        return {"day": date.fromordinal(day).isoformat(), "matches": int(rows.sum()), "features": math.inf, "app_lambda": math.inf}
    a, b = built["X"], data["X"][rows]
    same_gaps = bool((np.isnan(a) == np.isnan(b)).all())
    return {"day": date.fromordinal(day).isoformat(), "matches": int(rows.sum()),
            "features": float(np.nanmax(np.abs(a - b))) if same_gaps else math.inf,
            "app_lambda": float(np.abs(built["stack"] - data["stack"][rows]).max())}  # fmt: skip


def busiest_days(day: np.ndarray, years: tuple[int, ...] = (2006, 2010, 2013, 2015, 2018, 2020, 2023, 2025)) -> list[int]:
    """The day with the most matches of each of these seasons."""
    season = np.array([cm.season_of(date.fromordinal(int(d))) for d in np.unique(day)])
    days, counts = np.unique(day, return_counts=True)
    return [int(days[season == s][counts[season == s].argmax()]) for s in years]


# ------------------------------------------------------------------------------------------------------ description


def worked_example(X: np.ndarray, fit: np.ndarray, row: int, names: tuple[str, ...] = ("home_gf5", "home_shots20_for", "elo_diff")) -> list[dict[str, Any]]:
    """What the preprocessing does to a few values of one row: raw, filled, scaled, and the "was missing" flag."""
    prep = cm._prep().fit(X[fit])
    fill, scale = prep[0], prep[1]
    flagged = {int(f): len(N) + k for k, f in enumerate(fill.indicator_.features_)}
    z = prep.transform(X[row : row + 1])[0]
    out = []
    for name in names:
        i = N.index(name)
        raw = None if np.isnan(X[row, i]) else round(float(X[row, i]), 4)
        out.append({"column": name, "raw": raw, "median": round(float(fill.statistics_[i]), 4), "mean": round(float(scale.mean_[i]), 4), "sd": round(float(scale.scale_[i]), 4),
                    "scaled": round(float(z[i]), 3), "flag": None if i not in flagged else int(raw is None)})  # fmt: skip
    return out


# The columns of the histograms: lowest edge, highest edge, bin width, in the unit people read (Elo points, not points / 400)
BINS = {
    "home_gf5": (-0.1, 3.5, 0.2), "home_pts20": (0.025, 2.875, 0.15), "home_shots20_for": (5, 21, 1), "home_sot20_for": (1.5, 10, 0.5),
    "elo_diff": (-500, 500, 50), "home_log_rest_days": (1, 5, 0.25), "home_season_matches": (0, 46, 2), "div_prev_draw_rate": (0.18, 0.36, 0.01),
}  # fmt: skip


def histogram(values: np.ndarray, splits: dict[str, np.ndarray], low: float, high: float, width: float) -> dict[str, Any]:
    """Share of the matches of each split per bin. Missing values are left out; the end bins hold everything beyond them too."""
    edges = np.arange(low, high + width / 2, width)
    out: dict[str, Any] = {"edges": [round(float(e), 3) for e in edges]}
    for name, rows in splits.items():
        v = values[rows & ~np.isnan(values)]
        counts = np.histogram(np.clip(v, edges[0], edges[-1] - 1e-9), edges)[0]
        out[name] = {"mean": round(float(v.mean()), 3), "share": [round(float(c), 4) for c in counts / len(v)]}
    return out


PER_TEAM_ORDER = ("gf5", "ga5", "pts5", "gf20", "ga20", "pts20", "venue_gf10", "venue_ga10", "venue_pts10", "shots20_for", "shots20_against",
                  "sot20_for", "sot20_against", "log_matches", "season_matches", "log_rest_days", "tier_change")  # fmt: skip
HEATMAP_ORDER = [f"{side}_{c}" for side in ("home", "away") for c in PER_TEAM_ORDER] + ["elo_diff", "elo_level", "div_prev_home_goals", "div_prev_away_goals", "div_prev_draw_rate"]  # what belongs together stands together


def describe(data: dict[str, np.ndarray]) -> dict[str, Any]:
    """Missing values, spread and overlap of the columns, change from training to test, and the link with the result."""
    X, S, y = data["X"], data["stack"], data["y"]
    season = np.array([cm.season_of(date.fromordinal(int(d))) for d in data["day"]])
    splits = {"train": season < cm.VAL_START.year, "validation": (season >= cm.VAL_START.year) & (season < cm.TEST_START.year), "test": season >= cm.TEST_START.year}
    tr, te = splits["train"], splits["test"]
    mean, sd = np.nanmean(X[tr], 0), np.nanstd(X[tr], 0)
    drift = (np.nanmean(X[te], 0) - mean) / sd
    r = np.ma.corrcoef(np.ma.masked_invalid(X[tr]), rowvar=False).filled(np.nan)
    pairs = [[N[j], N[i], round(float(r[i, j]), 3)] for i in range(len(N)) for j in range(i) if abs(r[i, j]) > 0.8]
    order = [N.index(c) for c in HEATMAP_ORDER]
    distributions = {c: histogram(X[:, N.index(c)] * (400 if c == "elo_diff" else 1), {"train": tr, "test": te}, *bins) for c, bins in BINS.items()}

    def with_result(i: int, target: np.ndarray) -> float:
        ok = ~np.isnan(X[tr, i])
        return round(float(np.corrcoef(X[tr, i][ok], target[tr][ok])[0, 1]), 3)

    home_minus_away, draw = (y == 0) * 1.0 - (y == 2), (y == 1) * 1.0
    columns = {
        name: {
            "missing": {k: round(float(np.isnan(X[m, i]).mean()), 4) for k, m in splits.items()},
            "mean_train": round(float(mean[i]), 3), "sd_train": round(float(sd[i]), 3), "drift_in_sd": round(float(drift[i]), 2),
            "r_with_home_minus_away_win": with_result(i, home_minus_away), "r_with_draw": with_result(i, draw),
        }
        for i, name in enumerate(N)
    }  # fmt: skip

    gap = X[tr, N.index("elo_diff")] * 400
    edges = np.quantile(gap, np.linspace(0, 1, 11))
    tenth = np.clip(np.searchsorted(edges, gap, "right") - 1, 0, 9)
    elo = [{"mean_gap": round(float(gap[tenth == k].mean()), 1), "matches": int((tenth == k).sum()),
            "HDA": np.round(np.bincount(y[tr][tenth == k], minlength=3) / (tenth == k).sum(), 4).tolist()} for k in range(10)]  # fmt: skip

    rest = np.expm1(X[:, [N.index("home_log_rest_days"), N.index("away_log_rest_days")]]).max(1)
    long = rest > LONG_GAP
    names, n_long = np.unique(data["division"][long], return_counts=True)

    poisson = {}
    for i, (side, goals) in enumerate((("home", data["yh"][tr]), ("away", data["ya"][tr]))):
        lam = np.exp(S[tr, i])
        spread = (goals - lam) ** 2 / lam  # averages 1 when goals are Poisson around each match's own mean
        poisson[side] = {"dispersion": round(float(spread.mean()), 4), "se": round(float(spread.std() / math.sqrt(len(spread))), 4)}
    return {
        "matches": {k: int(m.sum()) for k, m in splits.items()}, "rows_with_a_gap": {k: round(float(np.isnan(X[m]).any(1).mean()), 4) for k, m in splits.items()},
        "columns": columns, "example": {"day": date.fromordinal(int(data["day"][0])).isoformat(), "division": str(data["division"][0]), "values": worked_example(X, tr, 0)},
        "distributions": distributions, "correlation_train": {"columns": HEATMAP_ORDER, "r": [[round(float(r[i, j]), 2) for j in order[:k]] for k, i in enumerate(order)]},
        "pairs_over_0.8": sorted(pairs, key=lambda p: -abs(p[2])), "elo_tenths_train": elo, "goal_dispersion_train": poisson,
        "long_gaps": {"over_days": LONG_GAP, "matches": {k: int((long & m).sum()) for k, m in splits.items()}, "longest_days": round(float(rest.max())),
                      "divisions": dict(zip(names.tolist(), n_long.tolist(), strict=True))},
    }  # fmt: skip


def run() -> None:
    data, _, key = cm.load_or_build_features()
    M = np.hstack([data["X"], data["stack"]])
    if bad := out_of_range(M):
        raise StepFailed("features outside their range: " + "; ".join(bad))
    with ProcessPoolExecutor(3) as pool:
        days = busiest_days(data["day"])
        leaks = [compare_day(day, built, data) for day, built in pool.map(rebuild_day, days)]
    if worst := [d for d in leaks if d["features"] > 0 or d["app_lambda"] > SOLVER]:
        raise StepFailed(f"rows change when later results are taken away: {worst}")
    d = describe(data)
    result = {"feature_key": key, "feature_inputs": cm.feature_inputs(), "leak_check": leaks, **d}
    columns, matches = d["columns"], d["matches"]
    gaps = d["rows_with_a_gap"]
    drifted = sorted((n for n in N if abs(columns[n]["drift_in_sd"]) >= 0.5), key=lambda n: -abs(columns[n]["drift_in_sd"]))
    by_draw = max(N, key=lambda n: abs(columns[n]["r_with_draw"]))
    by_result = max(N, key=lambda n: abs(columns[n]["r_with_home_minus_away_win"]))
    low, high = d["elo_tenths_train"][0], d["elo_tenths_train"][-1]
    spread = d["goal_dispersion_train"]
    away = d["long_gaps"]
    shot_means = d["distributions"]["home_sot20_for"]

    def dictionary(names: list[str]) -> list[list[Any]]:
        rows = []
        for n in names:
            c = (PER_TEAM | PER_MATCH)[n]
            where = [columns[x]["missing"] for x in ((f"home_{n}", f"away_{n}") if n in PER_TEAM else (n,)) if x in columns]
            share = f"{np.mean([w['train'] for w in where]):.1%} / {np.mean([w['test'] for w in where]):.1%}" if c.missing else ""
            rows.append([f"`{n}`", c.meaning, f"{c.low:.3g} to {c.high:.3g}", c.missing or "never", share])
        return rows

    md = f"""# Step 4: features

Generated by `scripts/ml_process.py`. {sum(matches.values()):,} matches x {len(N)} features, plus {len(cm.STACK_NAMES)} values of the app's own model for the stacked models.
Feature version `{key}`: it changes when the raw files, club-name aliases, app settings or feature code change.

| Split | Seasons | Matches | With at least one missing value |
|---|---|---|---|
| Training | 2005/06 to 2013/14 | {matches["train"]:,} | {gaps["train"]:.0%} |
| Validation | 2014/15 and 2015/16 | {matches["validation"]:,} | {gaps["validation"]:.0%} |
| Test | 2016/17 to 2025/26 | {matches["test"]:,} | {gaps["test"]:.0%} |

## No row has seen a later result

For {len(leaks)} busy match days, everything after the day was removed, the scores and shots of the day itself were replaced by nonsense (9-0 every
time), and the rows of the day were built again.

{table(["Day", "Matches", "Largest change, 39 features", "Largest change, app's log expected goals"], [
    [x["day"], x["matches"], f"{x['features']:.0f}" if x["features"] == 0 else f"{x['features']:.2g}", f"{x['app_lambda']:.0e}"] for x in leaks])}

The features are identical to the last bit. The app's expected goals move by at most {max(x["app_lambda"] for x in leaks) * 100:.4f}%, because its solver stops at a slightly
different point when fewer clubs are in the list; {SOLVER:.0e} is allowed. `tests/test_ml_features.py` makes the same check on made-up matches and shows
that it does find a leak when there is one.

## Columns

Each of these exists twice, as `home_...` and `away_...`:

{table(["Column", "Meaning", "Allowed values", "Missing when", "Missing in training / test"], dictionary(list(PER_TEAM)))}

And once per match:

{table(["Column", "Meaning", "Allowed values", "Missing when", "Missing in training / test"], dictionary(list(PER_MATCH)))}

## Missing values

![Missing values]({charts.save(charts.missing_values(columns), "4_missing")})

Shot counts are missing mostly in training, because several leagues started recording them later. **So:** each gap is filled with the training median
**and** marked with a yes/no column, so a model can tell a filled value from a real one ({len([n for n in N if columns[n]["missing"]["train"] > 0])} extra columns). Medians, means and standard deviations
come from the training rows of each fit only (tested in `tests/test_ml_features.py`). Step 6 compares this with the alternatives.

Example, the first training match ({d["example"]["day"]}, {charts.DIVISIONS[d["example"]["division"]]}):

{table(["Column", "Raw value", "Filled with the median", "Minus mean, divided by standard deviation", '"Was missing" flag'], [
    [f"`{e['column']}`", "missing" if e["raw"] is None else f"{e['raw']:.2f}", f"{e['median']:.2f}" if e["raw"] is None else "", f"({e['raw'] if e['raw'] is not None else e['median']:.2f} {'-' if e['mean'] >= 0 else '+'} {abs(e['mean']):.2f}) / {e['sd']:.2f} = {e['scaled']:.2f}",
     "" if e["flag"] is None else e["flag"]] for e in d["example"]["values"]])}

## Very long gaps between matches

In {sum(away["matches"].values())} matches ({away["matches"]["test"]} in the test seasons) one team had not played for more than {LONG_GAP} days, at most {away["longest_days"]:,}. Mostly these are clubs coming back from
a division that is not in the data: they did play, but the data does not show it. They are in {len(away["divisions"])} of the 18 divisions. **So:** the values are kept.
The column is a logarithm, which already holds them in ({away["longest_days"]:,} days becomes {math.log1p(away["longest_days"]):.1f}, a normal week {math.log1p(7):.1f}).

## How the values are spread

![Histograms]({charts.save(charts.feature_histograms(d["distributions"]), "4_histograms")})

Eight of the {len(N)} columns: six of the home team, two of the match. Form, points and the Elo gap have one hump and hardly move from training to test. Shots on target do move:
{shot_means["train"]["mean"]:.2f} per match in training, {shot_means["test"]["mean"]:.2f} in the test seasons ("Change from training to test" below). Rest days keep a second hump around
90 days, the summer break. **So:** no value is cut off or transformed further, and the models that need one scale get standardised columns.

## Which columns say the same

![Correlation]({charts.save(charts.correlation_heatmap(d["correlation_train"]), "4_correlation")})

{len(d["pairs_over_0.8"])} pairs of columns say nearly the same (|r| > 0.8, outlined): {"; ".join(f"`{a}` and `{b}` ({r:.2f})" for a, b, r in d["pairs_over_0.8"])}.
**So:** the linear models use L2 regularisation. In step 6, dropping one of each pair changes the scores by no more than chance.

## What the columns say about the result

![Elo and results]({charts.save(charts.elo_and_results(d["elo_tenths_train"]), "4_elo")})

The Elo gap orders matches well: from {low["HDA"][0]:.0%} home wins in the lowest tenth to {high["HDA"][0]:.0%} in the highest. `{by_result}` has the strongest link with
winning (r = {columns[by_result]["r_with_home_minus_away_win"]:+.2f}). No single column says much about draws (strongest: `{by_draw}`, r = {columns[by_draw]["r_with_draw"]:+.2f}), one reason why no model predicts them well.

## Change from training to test

{table(["Column", "Mean in training", "Shift in training standard deviations"], [[f"`{n}`", f"{columns[n]['mean_train']:.2f}", f"{columns[n]['drift_in_sd']:+.2f}"] for n in drifted])}

These shift by half a standard deviation or more. More matches in the data is expected as time passes; shots on target fell because of how they are counted
(step 3). **So:** every test season is forecast by a model refitted on all seasons before it.

## Goals around each match's own expectation

If goals were Poisson around the app's expected goals, the dispersion would be 1. In training it is {spread["home"]["dispersion"]:.3f} ± {spread["home"]["se"]:.3f} for home goals and {spread["away"]["dispersion"]:.3f} ± {spread["away"]["se"]:.3f}
for away goals. **So:** the Poisson assumption holds well enough.
"""
    write_report("4_features", result, md)
    print(f"  {sum(matches.values()):,} rows x {len(ALL)} columns in range; {len(leaks)} days rebuilt from the past alone, no leak")

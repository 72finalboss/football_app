"""Step 3: what the raw matches look like, before any feature is built.

Pre-match data: the matches step 2 passed on, i.e. exactly the rows the models use. What describes a design choice (goals
against Poisson, draw rates) uses the training seasons only. Live-model data: goal timing and stoppage time.

These figures were made after the first version of the models. They check the design; they did not choose it.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import compare_ml_algorithms as cm
import espn_scoreboards as es
import holdout_report as hr
import numpy as np

from app.engine.club_ratings import ClubResult
from app.engine.competitions import by_slug
from process import charts, checks
from process.common import table, write_report
from process.statsbomb_check import goal_bands


def poisson_pmf(mean: float, top: int = 6) -> list[float]:
    return [math.exp(-mean) * mean**k / math.factorial(k) for k in range(top + 1)]


def goals_and_results(matches: list[ClubResult]) -> dict[str, Any]:
    """Goals against a Poisson with the same mean, and results by season and by division."""
    from scipy.stats import chi2_contingency, spearmanr

    home = np.array([r.home_score for r in matches])
    away = np.array([r.away_score for r in matches])
    outcome = np.where(home > away, 0, np.where(home == away, 1, 2))
    season = np.array([cm.season_of(r.match_date) for r in matches])
    division = np.array([r.division for r in matches])
    train, test = season < cm.VAL_START.year, season >= cm.TEST_START.year

    def shares(rows: np.ndarray) -> list[float]:
        return np.round(np.bincount(outcome[rows], minlength=3) / rows.sum(), 4).tolist()

    goals = {}
    for side, g in (("home", home[train]), ("away", away[train])):
        mean = float(g.mean())
        goals[side] = {"mean": round(mean, 4), "var": round(float(g.var()), 4), "actual": [round(float((g == k).mean()), 4) for k in range(7)],
                       "poisson": [round(p, 4) for p in poisson_pmf(mean)]}  # fmt: skip
    seasons = {str(s): {"matches": int((season == s).sum()), "HDA": shares(season == s), "goals": round(float((home + away)[season == s].mean()), 3)}
               for s in np.unique(season).tolist()}  # fmt: skip
    divisions = {}
    for d in sorted(set(division.tolist())):
        a, b = train & (division == d), test & (division == d)
        divisions[d] = {"n_train": int(a.sum()), "HDA_train": shares(a), "goals_train": round(float((home + away)[a].mean()), 3),
                        "n_test": int(b.sum()), "HDA_test": shares(b)}  # fmt: skip
    counts = np.array([np.bincount(outcome[train & (division == d)], minlength=3) for d in divisions])
    chi2, p, df, _ = chi2_contingency(counts)
    rank = spearmanr([v["HDA_train"][1] for v in divisions.values()], [v["HDA_test"][1] for v in divisions.values()])
    return {
        "matches": len(matches), "train_matches": int(train.sum()), "goals_train": goals, "seasons": seasons, "divisions": divisions,
        "HDA_train": shares(train), "HDA_test": shares(test),
        "division_tests": {"chi2": round(float(chi2), 1), "df": int(df), "p": float(p), "cramers_v": round(math.sqrt(chi2 / counts.sum() / 2), 3),
                           "draw_rank_corr_train_test": round(float(rank.statistic), 2)},
    }  # fmt: skip


def band_shares(bands: Counter[int | str]) -> dict[str, Any]:
    total = sum(bands.values())
    return {"goals": total, "share_by_band": [round(bands[b] / total, 4) for b in charts.BANDS]}


def live_data() -> dict[str, Any]:
    """When goals fall and how much stoppage time is played, in the two sources of the live model."""
    replay, _ = hr.load_replay_fixtures()
    espn: Counter[int | str] = Counter(es.goal_band(e) for f in replay for e in f.events if e.type == "goal")
    stoppage: dict[str, list[float]] = defaultdict(list)
    for f in replay:
        if f.stoppage_played is not None:
            stoppage[f.slug].append(f.stoppage_played)
    rows = []
    for slug, v in stoppage.items():
        hit = by_slug(slug)
        rows.append({"slug": slug, "name": hit.label_en.replace(" · ESPN", "") if hit and hit.label_en else slug, "matches": len(v),
                     "mean": round(float(np.mean(v)), 3), "se": round(float(np.std(v, ddof=1) / math.sqrt(len(v))), 3)})  # fmt: skip
    files = sorted((checks.CACHE / "events").glob("*.json"))
    with ProcessPoolExecutor(4) as pool:
        statsbomb = Counter(b for bands in pool.map(goal_bands, files, chunksize=16) for b in bands)
    a, b = band_shares(espn), band_shares(statsbomb)
    return {
        "espn": {"matches": len(replay), **a}, "statsbomb": {"matches": len(files), **b},
        "largest_regular_time_difference": round(max(abs(p - q) for band, p, q in zip(charts.BANDS, a["share_by_band"], b["share_by_band"], strict=True) if isinstance(band, int)), 4),
        "stoppage_by_competition": sorted(rows, key=lambda r: -r["mean"]),
    }  # fmt: skip


def run() -> None:
    by_season, _ = checks.read_results(checks.Found())
    matches, _ = checks.model_rows([r for results in by_season.values() for r in results], checks.goals_model_window())
    data = goals_and_results(matches)
    means = checks.shot_means(by_season)
    changes = checks.shot_changes(means)
    jumps = [c for c in changes if abs(c["change"]) >= checks.JUMP]
    data["shots"] = {
        "means": means, "season_pairs": len(changes), "jumps": jumps,
        "median_change": {s: round(float(np.median([abs(c["change"]) for c in changes if c["stat"] == s])), 4) for s in ("shots", "sot")},
    }  # fmt: skip
    data["live"] = live = live_data()

    g, div, tests = data["goals_train"], data["divisions"], data["division_tests"]
    low, high = (f(div, key=lambda d: div[d]["HDA_train"][1]) for f in (min, max))
    worst = min(data["seasons"], key=lambda s: data["seasons"][s]["HDA"][0])
    first, last = live["stoppage_by_competition"][0], live["stoppage_by_competition"][-1]
    late = {k: live[k]["share_by_band"][-1] for k in ("espn", "statsbomb")}
    steady = sum(abs(j["goals_change"]) < 0.1 for j in jumps)
    md = f"""# Step 3: exploring the raw matches

Generated by `scripts/ml_process.py`. {data["matches"]:,} matches of 18 divisions, 2005/06 to 2025/26: the rows step 2 passed on.
Figures that bear on a design choice use the {data["train_matches"]:,} training matches (2005/06 to 2013/14) only.

> These figures were made after the first version of the models. They check the design; they did not choose it.

## Goals are close to Poisson

![Goals against Poisson]({charts.save(charts.goals_against_poisson(g), "3_goals")})

The variance is {g["home"]["var"] / g["home"]["mean"] - 1:.0%} (home) and {g["away"]["var"] / g["away"]["mean"] - 1:.0%} (away) above the mean, where a Poisson has them equal. Some of
that spread only reflects that teams differ; step 4 checks it again with each match's own expected goals.
**So:** goal models with a Poisson distribution are a reasonable starting point.

## Home advantage shrinks

![Results by season]({charts.save(charts.results_by_season(data["seasons"]), "3_seasons")})

Home wins fall from {data["HDA_train"][0]:.1%} in training to {data["HDA_test"][0]:.1%} in the test seasons, with the lowest value in {charts.season_label(int(worst))} ({data["seasons"][worst]["HDA"][0]:.1%}), when most
matches had no spectators. **So:** the split must follow time, and models are refitted before every season.

## Divisions differ in how often they draw

![Draws by division]({charts.save(charts.draws_by_division(div), "3_divisions")})

From {div[low]["HDA_train"][1]:.1%} ({charts.DIVISIONS[low]}) to {div[high]["HDA_train"][1]:.1%} ({charts.DIVISIONS[high]}). The differences are real (chi-square {tests["chi2"]:.0f}, {tests["df"]} degrees of freedom, p < 0.001) but
small (Cramér's V {tests["cramers_v"]:.2f}), and the order is fairly stable from training to test (rank correlation {tests["draw_rank_corr_train_test"]:.2f}).
**So:** each division's own draw rate of the previous season is a feature.

## The way shots are counted changes

![Shot recording]({charts.save(charts.shot_recording(means, jumps), "3_shots")})

From one season to the next, a division's average normally moves by {data["shots"]["median_change"]["shots"]:.0%} to {data["shots"]["median_change"]["sot"]:.0%}. In {len(jumps)} of {len(changes)} comparisons it moves by 20% or
more, while goals change by less than 10% in {steady} of those {len(jumps)}. The likely reason is a change in how shots are counted; the source does
not document one. **So:** step 6 tests whether the models depend on it.

{table(["Division", "Season", "Count", "Before", "After", "Change", "Change in goals"], [
    [charts.DIVISIONS[j["division"]], charts.season_label(j["season"]), "on target" if j["stat"] == "sot" else "shots", f"{j['before']:.1f}", f"{j['after']:.1f}",
     f"{j['change']:+.0%}", f"{j['goals_change']:+.0%}"] for j in jumps])}

## Live model: when goals fall

![Goal timing]({charts.save(charts.goal_timing(live), "3_goal_timing")})

The live model learns from StatsBomb events but runs on ESPN's feed, so the two should describe the same game. In regular time they do: the
share of goals in a 5-minute band differs by {live["largest_regular_time_difference"] * 100:.1f} percentage points at most. In second-half stoppage time they do not: {late["espn"]:.1%} of goals
on ESPN (2024 to 2026), {late["statsbomb"]:.1%} in StatsBomb, whose matches are mostly from 2015/16, when less time was added.
**So:** the live model takes stoppage time from recent ESPN matches, not from StatsBomb.

## Live model: stoppage time differs by competition

![Stoppage time]({charts.save(charts.stoppage_by_competition(live["stoppage_by_competition"]), "3_stoppage")})

From {last["mean"]:.1f} minutes ({last["name"]}) to {first["mean"]:.1f} ({first["name"]}) on average. More tables by competition: [`eda.md`](../eda.md).
"""
    write_report("3_eda", data, md)
    print(f"  {data['matches']:,} matches and {live['espn']['matches']:,} live feeds described, 6 charts")

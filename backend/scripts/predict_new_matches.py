#!/usr/bin/env python
"""Predict club matches that are NOT in the model's dataset and score the predictions.

The calibration dataset stops at FD_HISTORY_END (2026-07-01). This script reads results played after it:
  * the 2026/27 seasons of the 18 main European divisions (football-data.co.uk mmz4281/2627/*.csv),
  * the post-July-2026 rows of the single-file leagues (MLS, Brazil, Argentina, Japan, Scandinavia, ...).
Download them first into backend/.statsbomb_cache/new_matches_2026_27/ (see the README section "New matches").

Each match is predicted the way the app predicts it: ClubRatingsIndex.predict_ids with only results dated before
kick-off (earlier 2026/27 rounds included, as the app's auto-sync would have them). Nothing is refit: the
hyper-parameters are those in calibrated_params.json. Scored next to:
  * division base rates: home / draw / away shares of that league's last 365 days before 2026-07-01,
  * the strongest learners of scripts/compare_ml_algorithms.py (trained on seasons up to 2025/26),
  * bookmaker closing odds (outside reference only, never an input).

Usage:  python scripts/predict_new_matches.py   (writes reports/new_matches_2026_27.json)
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import compare_ml_algorithms as cmp  # noqa: E402
import fit_and_backtest as fb  # noqa: E402

from app.engine import inplay_model  # noqa: E402
from app.engine.club_ratings import (  # noqa: E402
    EXTRA_LEAGUES,
    MAIN_DIVISIONS,
    ClubResult,
    parse_football_data_csv,
    season_code,
)

NEW_DIR = fb.CACHE_DIR / "new_matches_2026_27"
REPORT_OUT = ROOT_DIR / "reports" / "new_matches_2026_27.json"
ML_REPORT = ROOT_DIR / "reports" / "ml_algorithm_comparison.json"
CUTOFF = fb.FD_HISTORY_END  # first day NOT in the calibration dataset
NEW_SEASON = CUTOFF.year  # 2026 -> the 2026/27 European season


def new_files() -> list[tuple[str, Path]]:
    files = [(d, NEW_DIR / f"{season_code(NEW_SEASON)}-{d}.csv") for d in MAIN_DIVISIONS]
    files += [(d, NEW_DIR / f"{d}.csv") for d in EXTRA_LEAGUES]
    return [(d, p) for d, p in files if p.exists()]


def load_new_results() -> list[ClubResult]:
    rows: list[ClubResult] = []
    for div, path in new_files():
        text = path.read_bytes().decode("utf-8", errors="replace")
        rows.extend(r for r in parse_football_data_csv(text, div) if r.match_date >= CUTOFF)
    return sorted(rows, key=lambda r: (r.match_date, r.division, r.home))


def division_base_rates(idx, divisions: set[str]) -> dict[str, np.ndarray]:
    lo = (CUTOFF - timedelta(days=365)).toordinal()
    out = {}
    for div in divisions:
        dv = idx.didx[div]
        m = (idx.di == dv) & (idx.d >= lo) & (idx.d < CUTOFF.toordinal()) & ~idx.cup_row
        yh, ya = idx.yh[m], idx.ya[m]
        out[div] = np.array([np.mean(yh > ya), np.mean(yh == ya), np.mean(yh < ya)]) if m.any() else None
    return out


def main() -> None:
    t0 = time.time()
    new = load_new_results()
    if not new:
        raise SystemExit(f"No results dated >= {CUTOFF} under {NEW_DIR}: download the 2026/27 files first.")
    print(f"{len(new):,} completed matches dated {new[0].match_date} .. {new[-1].match_date} (not in the dataset)")

    # 1) the app's own prediction path, app config (daily GLM refits), every new match
    idx, cal = cmp.build_index(extra_results=new, refit_step_days=None)
    rho = cal.dixon_coles_rho
    preds = [idx.predict_ids(r.home, r.away, r.match_date, neutral=r.neutral, division=r.division) for r in new]
    ok = np.array([p is not None for p in preds])
    rated = [r for r, good in zip(new, ok, strict=True) if good]
    lam = np.array([p for p in preds if p is not None])
    p_app = inplay_model.kickoff_outcome_probs(lam[:, 0], lam[:, 1], rho)
    y = np.array([0 if r.home_score > r.away_score else (1 if r.home_score == r.away_score else 2) for r in rated])
    base = division_base_rates(idx, {r.division for r in rated})
    has_base = np.array([base[r.division] is not None for r in rated])
    p_base = np.array([base[r.division] if base[r.division] is not None else [np.nan] * 3 for r in rated])
    extra = cmp.load_extra_columns(new_files())
    od = np.array([
        (extra.get((r.match_date.toordinal(), r.home, r.away)) or (0, 0, 0, 0, None))[4] or (np.nan,) * 3 for r in rated
    ])
    has_odds = ~np.isnan(od).any(axis=1)

    report: dict[str, Any] = {
        "new_matches": len(new),
        "window": [new[0].match_date.isoformat(), new[-1].match_date.isoformat()],
        "rated_by_app": int(ok.sum()),
        "not_rated": f"clubs with fewer than {idx.config.min_matches} results in the GLM window (the fitted rating threshold;"
        " newcomers from leagues outside the data)",
        "all_rated_matches": {
            "app_prior": cmp.score(p_app[has_base], y[has_base]),
            "division_base_rates": cmp.score(p_base[has_base], y[has_base]),
            "n": int(has_base.sum()),
        },
        "with_closing_odds": {
            "n": int(has_odds.sum()),
            "app_prior": cmp.score(p_app[has_odds], y[has_odds]),
            "closing_odds": cmp.score(od[has_odds], y[has_odds]),
        },
        "paired_app_vs_base_rates": cmp.paired_ll_diff(
            p_app[has_base], p_base[has_base], y[has_base], np.array([r.match_date.toordinal() for r in rated])[has_base]
        ),
    }
    by_div: dict[str, list[int]] = defaultdict(list)
    for k, r in enumerate(rated):
        by_div[r.division].append(k)
    report["per_division"] = {
        div: {
            "n": len(ks),
            "app_log_loss": cmp.score(p_app[ks], y[ks])["log_loss"],
            "base_rate_log_loss": cmp.score(p_base[ks], y[ks])["log_loss"] if base[div] is not None else None,
            "odds_log_loss": cmp.score(od[ks][has_odds[ks]], y[ks][has_odds[ks]])["log_loss"] if has_odds[ks].any() else None,
            "app_accuracy": cmp.score(p_app[ks], y[ks])["accuracy"],
        }
        for div, ks in sorted(by_div.items())
    }
    # the latest Premier League round as a readable sample
    e0 = [k for k, r in enumerate(rated) if r.division == "E0"]
    if e0:
        last_day = max(rated[k].match_date for k in e0)
        sample = [k for k in e0 if (last_day - rated[k].match_date).days <= 4]
        report["sample_latest_premier_league_round"] = [
            {
                "date": rated[k].match_date.isoformat(),
                "match": f"{rated[k].home.split('/', 1)[1]} v {rated[k].away.split('/', 1)[1]}",
                "result": f"{rated[k].home_score}-{rated[k].away_score}",
                "app_p_home_draw_away": [round(float(v), 3) for v in p_app[k]],
                "closing_odds_p": [round(float(v), 3) for v in od[k]] if has_odds[k] else None,
            }
            for k in sample
        ]

    # 2) the strongest learners of the algorithm comparison, refit on every season up to 2025/26
    ml = json.loads(ML_REPORT.read_text(encoding="utf-8")) if ML_REPORT.exists() else {}
    if ml.get("complete"):
        learners = sorted(
            (k for k in ml["models"] if k not in ("base_rates", "app_prior")),
            key=lambda k: ml["models"][k]["test"]["log_loss"],
        )[:3]
        idx7, _ = cmp.build_index(extra_results=new, refit_step_days=7)
        feats = cmp.build_features(
            idx7, cmp.load_extra_columns(cmp.cached_main_division_files() + new_files()), end=date(NEW_SEASON + 1, 7, 1)
        )
        X, S, yy, dd = feats["X"], feats["stack"], feats["y"], feats["day"]
        tr, te = dd < CUTOFF.toordinal(), dd >= CUTOFF.toordinal()
        p_app_ml = inplay_model.kickoff_outcome_probs(np.exp(S[te, 0]), np.exp(S[te, 1]), rho)
        block: dict[str, Any] = {"n": int(te.sum()), "app_prior": cmp.score(p_app_ml, yy[te])}
        od_ml = feats["odds"][te]
        h_ml = ~np.isnan(od_ml).any(axis=1)
        block["closing_odds_on_rows_with_odds"] = {"n": int(h_ml.sum()), **cmp.score(od_ml[h_ml], yy[te][h_ml])}
        grid = cmp.model_grid(rho)
        for name in learners:
            base_name = name.replace("+app_prior", "")
            F = np.hstack([X, S]) if name.endswith("+app_prior") else X
            label = ml["models"][name]["chosen"].split(", rounds=")[0]
            make = dict(grid[base_name][1])[label]
            m = make()
            if isinstance(m, cmp.XGB):
                m.n_rounds = int(ml["models"][name]["chosen"].split("rounds=")[1])
            m.fit(F[tr], yy[tr], yh=feats["yh"][tr], ya=feats["ya"][tr])
            p = m.predict_proba(F[te])
            block[name] = {
                **cmp.score(p, yy[te]),
                "paired_vs_app_prior": cmp.paired_ll_diff(p, p_app_ml, yy[te], dd[te]),
            }
        report["main_divisions_vs_ml_learners"] = block

    report["seconds"] = round(time.time() - t0, 1)
    REPORT_OUT.parent.mkdir(parents=True, exist_ok=True)
    REPORT_OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("per_division", "sample_latest_premier_league_round")}, indent=1))
    print(f"Wrote {REPORT_OUT}")


if __name__ == "__main__":
    main()

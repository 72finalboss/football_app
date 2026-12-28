"""Step 6: how good the forecasts are, whether each preprocessing choice earns its place, and what the result depends on.

Reads the features and the test forecasts of the comparison (`compare_ml_algorithms.py`), refuses to mix versions, and
refits one logistic regression per question (`refits.py`). Nothing here chose a setting.
"""

from __future__ import annotations

import json
from typing import Any

import compare_ml_algorithms as cm
import numpy as np

from app.engine import inplay_model
from process import charts, refits
from process.calibration import RESULTS, alerts, profile
from process.common import BACKEND, StepFailed, table, write_report

BEST = "multinomial_logistic+app_prior"
CLEAR = 2.81  # |z| that is beyond chance at the 5% level when 10 changes are tried (Bonferroni)
NEW_MATCHES = BACKEND / "reports" / "new_matches_2026_27.json"  # written by predict_new_matches.py


def check_versions(keys: dict[str, str]) -> str:
    """The one feature version every input was made from."""
    if len(set(keys.values())) != 1:
        raise StepFailed("results from different feature versions: " + ", ".join(f"{k} {v}" for k, v in keys.items()) + ". Rerun the comparison")
    return next(iter(keys.values()))


def check_reproduced(name: str, ours: np.ndarray, reported: np.ndarray, tolerance: float = 1e-6) -> None:
    """A refit must give the comparison's own forecasts, or its variants say nothing about the comparison."""
    if (gap := float(np.abs(ours - reported).max())) > tolerance:
        raise StepFailed(f"the refit of {name} differs from the comparison's forecasts by up to {gap:.2g}")


def check_scores(name: str, ours: dict[str, float], reported: dict[str, float]) -> None:
    if wrong := {k: (ours[k], v) for k, v in reported.items() if ours[k] != v}:
        raise StepFailed(f"{name}: the saved forecasts do not give the reported scores: {wrong}")


def paired(p: np.ndarray, reference: np.ndarray, y: np.ndarray, day: np.ndarray) -> dict[str, float]:
    """Gain in log-loss over the reference on the same matches, with a standard error by match day."""
    d = cm.paired_ll_diff(p, reference, y, day)
    return {"gain": d["log_loss_gain"], "se": d["se"], "z": d["z"]}


def best_threshold(p: np.ndarray, hit: np.ndarray) -> float:
    """The alert threshold with the highest F2 (the higher threshold on ties)."""
    grid = np.round(np.arange(0.0, 0.4001, 0.0025), 4)
    f2 = [alerts(p, hit, p >= t)["f2"] for t in grid]
    return float(max(t for t, f in zip(grid, f2, strict=True) if f == max(f2)))


def run() -> None:
    report = json.loads(cm.REPORT_OUT.read_text(encoding="utf-8"))
    if not report["complete"]:
        raise StepFailed("the comparison stopped before its last model: run it again")
    with np.load(cm.CHECKPOINT) as f:
        forecasts = {k: f[k] for k in f.files if k != "model_key"}
    data = refits.load()
    key = check_versions({"features": str(data["key"]), "forecasts": str(forecasts.pop("key")), "report": report["feature_key"]})
    for name in ("multinomial_logistic", BEST):
        if report["models"][name]["chosen"] != f"C={refits.C:g}":
            raise StepFailed(f"{name} was chosen with {report['models'][name]['chosen']}, the refits use C={refits.C:g}")

    season, S = data["season"], data["stack"]
    train, va, te = season < cm.VAL_START.year, (season >= cm.VAL_START.year) & (season < cm.TEST_START.year), season >= cm.TEST_START.year
    y, day, odds = data["y"][te], data["day"][te], data["odds"][te]
    played = ~refits.awarded(data)[te]
    app = inplay_model.kickoff_outcome_probs(np.exp(S[te, 0]), np.exp(S[te, 1]), report["protocol"]["dixon_coles_rho"])
    base = np.array([np.mean(data["y"][train] == c) for c in range(3)])

    refit = refits.run_all()
    p_test = {name: P[te] for name, (P, _) in refit.items()}
    check_reproduced("multinomial_logistic", p_test["submitted"], forecasts["multinomial_logistic"])
    check_reproduced(BEST, p_test["stacked"], forecasts[BEST])

    # 1. every model on the same test matches
    best = forecasts[BEST]
    forecasts |= {"app_prior": app, "base_rates": np.tile(base, (len(y), 1)), "elo_only": p_test["elo_only"]}
    models: dict[str, Any] = {}
    for name, p in forecasts.items():
        models[name] = profile(p, y)
        if name in report["models"]:
            check_scores(name, models[name]["scores"], report["models"][name]["test"])
        vs = paired(p, best, y, day) if name != BEST else {"gain": 0.0, "se": 0.0, "z": 0.0}
        models[name]["behind_best"] = {**vs, "gain": round(0.0 - vs["gain"], 5), "z": round(0.0 - vs["z"], 2)}
    models["closing_odds"] = profile(odds[played], y[played])
    check_scores("closing_odds", models["closing_odds"]["scores"], report["bookmaker_reference"]["closing_odds"])
    vs = paired(odds[played], best[played], y[played], day[played])
    models["closing_odds"]["behind_best"] = {**vs, "gain": -vs["gain"], "z": -vs["z"]}

    # 2. one preprocessing choice at a time
    y_va, day_va = data["y"][va], data["day"][va]
    ablation = {
        name: {
            "change": change,
            "rows_changed": refit[name][1],
            "validation": paired(refit[name][0][va], refit["submitted"][0][va], y_va, day_va),
            "test": paired(p_test[name], p_test["submitted"], y, day),
        }
        for name, change in refits.PREPROCESSING.items()
    }

    # 3. does the main result, best model against the app's own, survive other choices?
    def main_result(p: np.ndarray, rows: np.ndarray) -> dict[str, float]:
        return paired(p[rows], app[rows], y[rows], day[rows])

    everything = np.ones(len(y), bool)
    robustness = {
        "reported": {"change": "As reported", "matches": len(y), "gain_over_app": main_result(best, everything)},
        "awarded_not_scored": {"change": "Awarded matches not scored", "matches": int(played.sum()), "gain_over_app": main_result(best, played)},
        "stacked_without_awarded": {"change": "Awarded matches neither scored nor in training", "matches": int(played.sum()),
                                    "gain_over_app": main_result(p_test["stacked_without_awarded"], played)},
        **{name: {"change": refits.ROBUSTNESS[name], "matches": len(y), "gain_over_app": main_result(p_test[name], everything)}
           for name in ("stacked_clean_prior", "stacked_division_one_hot")},
    }  # fmt: skip
    seeds = {str(cm.SEED): models["mlp_neural_net"]["scores"]} | {str(s): cm.score(p_test[f"mlp_seed_{s}"], y) for s in refits.MLP_SEEDS}

    # 4. draws
    draw, draw_va = y == 1, y_va == 1
    threshold = best_threshold(refit["stacked"][0][va][:, 1], draw_va)
    top = best[:, 1] >= np.quantile(best[:, 1], 0.9)
    draws = {
        "threshold_from_validation": threshold,
        "alerts_at_threshold": alerts(best[:, 1], draw, best[:, 1] >= threshold),
        "alerts_top_10_percent": alerts(best[:, 1], draw, top),
        "range_of_forecasts": [round(float(best[:, 1].min()), 4), round(float(best[:, 1].max()), 4)],
    }
    divisions = {}
    for d in np.unique(data["division"][te]).tolist():
        rows = data["division"][te] == d
        said, was, n = float(best[rows, 1].mean()), float(draw[rows].mean()), int(rows.sum())
        divisions[d] = {"matches": n, "predicted": round(said, 4), "observed": round(was, 4), "z": round((was - said) / float(np.sqrt(was * (1 - was) / n)), 2)}
    off = [d for d, v in divisions.items() if abs(v["z"]) > 1.96]

    goals = {
        side: {"expected": round(float(np.exp(S[te, i]).mean()), 4), "scored": round(float(g[te].mean()), 4)}
        for i, (side, g) in enumerate((("home", data["yh"]), ("away", data["ya"])))
    }
    result = {"feature_key": key, "model_key": report["model_key"], "n_test": len(y), "awarded": int((~played).sum()), "models": models, "ablation": ablation,
              "robustness": robustness, "mlp_seeds": seeds, "draws": draws, "draws_by_division": divisions, "goals": goals}  # fmt: skip

    new = json.loads(NEW_MATCHES.read_text(encoding="utf-8"))
    recent = new["main_divisions_vs_ml_learners"]
    later = {"matches": recent["n"], "window": new["window"], "log_loss": {m: recent[m]["log_loss"] for m in (BEST, "xgboost+app_prior", "app_prior")},
             "gain_over_app": {k: v for k, v in zip(("gain", "se", "z"), recent[BEST]["paired_vs_app_prior"].values(), strict=True)}}  # fmt: skip
    result["after_the_data_ends"] = later

    def pm(g: dict[str, float]) -> str:
        return f"{g['gain']:+.5f} ± {g['se']:.5f}"

    top_model, prior, market = models[BEST], models["app_prior"], models["closing_odds"]
    gain = robustness["reported"]["gain_over_app"]
    hard = top_model["hard"]
    slopes = {m: [models[m]["by_result"][r]["recalibration"]["slope"] for r in RESULTS] for m in (BEST, "app_prior", "closing_odds")}
    order = sorted(models, key=lambda m: models[m]["scores"]["log_loss"])
    losses = [v["log_loss"] for v in seeds.values()]
    clear = [a["change"] for a in ablation.values() if min(a["validation"]["z"], a["test"]["z"]) < -CLEAR]
    better = [a["change"] for a in ablation.values() if max(a["validation"]["z"], a["test"]["z"]) > CLEAR]
    maybe = [
        f"{a['change'][0].lower() + a['change'][1:]} (z {a[s]['z']:+.1f} on {s}, {a[o]['z']:+.1f} on {o})"
        for a in ablation.values()
        for s, o in (("validation", "test"), ("test", "validation"))
        if 1.96 < a[s]["z"] <= CLEAR
    ]
    md = f"""# Step 6: evaluation

Generated by `scripts/ml_process.py`. {len(y):,} test matches, 2016/17 to 2025/26; every model is refitted before each season on earlier seasons only.
Feature version `{key}`, model version `{report["model_key"]}`: the features, the forecasts and the report were checked to come from the same one.

> The settings were chosen on 2014/15 and 2015/16. But these test seasons have been looked at many times while the project was built, and
> the checks below were made after the design. Read them as a description, not as a first and only look at unseen data. The last section
> has the matches played after the data ends.

± is one standard error, with matches of the same day treated as dependent. A gain is a lower log-loss.

## Models

![Models]({charts.save(charts.model_ranking(models), "6_models")})

{table(["Model", "Log-loss", "Brier", "RPS", "Accuracy", "Macro F1", "Calibration error", "Behind the best (minus: ahead)"], [
    [charts.MODELS[m][0], f"{(s := models[m]['scores'])['log_loss']:.4f}", f"{s['brier']:.4f}", f"{s['rps']:.4f}", f"{s['accuracy']:.1%}",
     f"{models[m]['hard']['macro']['f1']:.3f}", f"{models[m]['average_ece']:.4f}", "" if m == BEST else pm(models[m]["behind_best"])] for m in order])}

- The best trained model beats the app's own model by {pm(gain)}: a real difference (z {gain["z"]:.1f}), but a small one.
- Bookmakers' closing odds are better than every model here by {abs(market["behind_best"]["gain"]):.4f} or more. They are scored on the {market["n"]:,} matches
  that have odds and are never a feature.
- Naive Bayes is worse than guessing the base rates: its assumption that the features are independent is far from true here.

## Calibration: are the probabilities honest?

![Calibration]({charts.save(charts.reliability(models), "6_calibration")})

{table(["Forecaster", "Slope home / draw / away", "Calibration error", "Brier lost to miscalibration", "Brier gained by telling matches apart"], [
    [charts.MODELS[m][0], " / ".join(f"{s:.2f}" for s in slopes[m]), f"{models[m]['average_ece']:.4f}", f"{models[m]['brier_parts']['reliability']:.5f}",
     f"{models[m]['brier_parts']['resolution']:.5f}"] for m in slopes])}

A slope of 1 is perfect, below 1 too bold, above 1 too timid. The app expects {goals["home"]["expected"]:.2f} home and {goals["away"]["expected"]:.2f} away goals per match;
{goals["home"]["scored"]:.2f} and {goals["away"]["scored"]:.2f} were scored.

## Taking the likeliest result as the prediction

{table(["Actual (rows), predicted (columns)", "Home", "Draw", "Away"], [[r.capitalize(), *row] for r, row in zip(RESULTS, hard["confusion"], strict=True)])}

{table(["Result", "Precision", "Recall", "False-positive rate", "F1", "F2"], [
    [r.capitalize(), *(f"{v:.3f}" for v in hard["by_result"][r].values())] for r in RESULTS])}

A draw is almost never the likeliest result: predicted draw chances only run from {draws["range_of_forecasts"][0]:.0%} to {draws["range_of_forecasts"][1]:.0%}. So accuracy and F1 say little about draws, and the
project is judged on probabilities. As an alert, the 10% of matches with the highest draw chance end in a draw {draws["alerts_top_10_percent"]["precision"]:.1%} of the time,
{draws["alerts_top_10_percent"]["lift"]:.2f} times the average. The threshold with the best F2 on validation ({threshold:.4f}) flags {draws["alerts_at_threshold"]["rate"]:.0%} of matches: F2 rewards recall so much that it
is of no use for choosing alerts here.

By division, predicted and observed draw rates differ by more than chance (|z| > 1.96) in {len(off)} of {len(divisions)}{": " + ", ".join(f"{charts.DIVISIONS[d]} ({divisions[d]['predicted']:.1%} predicted, {divisions[d]['observed']:.1%} observed)" for d in off) if off else ""}.
About one would be expected by chance.

## Does each preprocessing choice earn its place?

![Preprocessing choices]({charts.save(charts.ablation(ablation), "6_ablation")})

One change at a time to the logistic regression on 39 features.

{table(["Change", "Validation gain", "z", "Test gain", "z"], [
    [a["change"], pm(a["validation"]), f"{a['validation']['z']:+.1f}", pm(a["test"]), f"{a['test']['z']:+.1f}"] for a in sorted(ablation.values(), key=lambda a: a["test"]["gain"])])}

- Changes that clearly hurt on validation or test (|z| > {CLEAR}, which allows for {len(ablation)} comparisons): {"; ".join(c[0].lower() + c[1:] for c in clear)}.
- Changes that clearly help on either: {"; ".join(better) if better else "none, so every choice stays"}.
- Changes that look better by the usual line for a single comparison (z > 1.96) but not by this one: {"; ".join(maybe) if maybe else "none"}.
  The stricter line was set on 2026-12-28, after these results were known. Neither line gives a change that helps on both.
- The shot-count jumps found in step 3 do not matter: dividing by the league's average changes the test log-loss by {ablation["league_relative_shots"]["test"]["gain"]:+.5f}.
- The impossible on-target counts change the features of {ablation["raw_inconsistent_shots"]["rows_changed"]:,} matches and no score.

## Does the main result depend on other choices?

Gain of the best model over the app's own model:

{table(["Variant", "Matches scored", "Gain", "z"], [[r["change"], r["matches"], pm(r["gain_over_app"]), f"{r['gain_over_app']['z']:+.1f}"] for r in robustness.values()])}

- {result["awarded"]} test matches have no odds at all; nearly all are results awarded at the desk instead of played. They were found by their missing
  odds, which only works from 2016/17 on.
- The app's own settings were chosen on 2010/11 to 2015/16, seasons the best model also trains on. Without those seasons the gain is
  smaller, partly because the model then learns from fewer matches.
- The neural network with {len(seeds)} random seeds: log-loss {min(losses):.5f} to {max(losses):.5f}. The seed does not change its place.

## Matches played after the data ends

`predict_new_matches.py` scored the finished models on {later["matches"]:,} matches of the same divisions, {new["window"][0]} to {new["window"][1]}. No setting was chosen on
them, though they were scored again after each new version of the app's own model. The best model again beats the app's own, by {pm(later["gain_over_app"])} ({later["log_loss"][BEST]:.4f} against {later["log_loss"]["app_prior"]:.4f}). That is the same direction and size, but with so few
matches it is not proof on its own (z {later["gain_over_app"]["z"]:.1f}).
"""
    write_report("6_evaluate", result, md)
    print(f"  {len(models)} forecasters scored, {len(refit)} refits; best {top_model['scores']['log_loss']:.5f}, app {prior['scores']['log_loss']:.5f}")

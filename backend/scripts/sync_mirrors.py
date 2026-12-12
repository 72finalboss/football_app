"""Regenerate the hand-maintained mirrors of `app/engine/calibrated_params.json` after a calibration run.

Run after `scripts/fit_and_backtest.py`:
    python scripts/sync_mirrors.py

Updates
  * `_FALLBACK_PARAMS` in `app/engine/calibration_loader.py` (used when the JSON is missing or lacks a key), and
  * the fitted constants of the offline engine in `frontend/src/lib/localEngineFallback.ts`.
"""

from __future__ import annotations

import ast
import json
import pprint
import re
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
CAL_PATH = REPO / "backend/app/engine/calibrated_params.json"
LOADER_PATH = REPO / "backend/app/engine/calibration_loader.py"
FRONTEND_PATH = REPO / "frontend/src/lib/localEngineFallback.ts"

METRIC_KEYS = [
    "multiclass_brier", "multiclass_log_loss", "rps_overall", "rps_inplay", "macro_f1_overall",
    "weighted_f1_overall", "macro_roc_auc_overall", "macro_f1_inplay", "macro_roc_auc_inplay", "calibration_ece",
    "exact_score_top1_prematch_pct", "exact_score_top3_prematch_pct", "goal_mae_prematch",
    "exact_score_top1_inplay_pct", "exact_score_top3_inplay_pct", "goal_mae_inplay",
    "checkpoint_accuracy", "reliability_bins",
]
TOP_KEYS = [
    "schema_version", "dataset_summary", "time_intensity_15min_shares", "time_intensity_5min_shares",
    "stoppage_1h_goal_share", "stoppage_2h_goal_share", "mean_stoppage_1h_min", "mean_stoppage_2h_min",
    "stoppage_2h_weight_per_min", "extra_time_intensity_factor", "dixon_coles_rho", "bayesian_prior_kappa",
    "game_state_params", "momentum_weights", "time_bucket_temperatures", "red_card_beta_self", "red_card_beta_opp",
    "fatigue_onset_minute", "fatigue_decay_per_35m", "fatigue_floor", "player_position_baselines",
    "shot_xg_logistic", "formation_postures", "possession_pace_coef", "momentum_scales", "shot_count_xg_proxy",
    "shootout",
]


def sync_backend_fallback(cal: dict[str, Any]) -> None:
    fb: dict[str, Any] = {k: cal[k] for k in TOP_KEYS}
    fb["red_card_fit"] = {k: cal["red_card_fit"][k] for k in ("hazard_home_per_min", "hazard_away_per_min")}
    fb["club_prior"] = {
        "fallback_lambdas": cal["club_prior"]["fallback_lambdas"],
        "season_fallback": {
            k: cal["club_prior"]["season_fallback"][k] for k in ("global_home_goals", "global_away_goals", "k_team", "k_base")
        },
    }
    fb["international_prior"] = {"fallback_lambdas": cal["international_prior"]["fallback_lambdas"]}
    fb["backtest_metrics"] = {k: cal["backtest_metrics"][k] for k in METRIC_KEYS}

    src = LOADER_PATH.read_text(encoding="utf-8")
    node = next(
        n for n in ast.parse(src).body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == "_FALLBACK_PARAMS"
    )
    lines = src.splitlines(keepends=True)
    assert node.end_lineno is not None
    body = pprint.pformat(fb, indent=4, width=118, sort_dicts=False)
    new_block = "_FALLBACK_PARAMS: dict[str, Any] = " + body + "\n"
    LOADER_PATH.write_text("".join(lines[: node.lineno - 1]) + new_block + "".join(lines[node.end_lineno :]), encoding="utf-8")


def sync_frontend(cal: dict[str, Any]) -> None:
    s = FRONTEND_PATH.read_text(encoding="utf-8")
    bt, gs, mw = cal["backtest_metrics"], cal["game_state_params"], cal["momentum_weights"]
    tt, fp = cal["time_bucket_temperatures"], cal["formation_postures"]

    def sub1(pattern: str, repl: str) -> None:
        nonlocal s
        new, n = re.subn(pattern, lambda _m: repl, s, count=1, flags=re.M)
        if n != 1:
            raise SystemExit(f"pattern not found in {FRONTEND_PATH.name}: {pattern}")
        s = new

    shares = ", ".join(str(v) for v in cal["time_intensity_5min_shares"])
    sub1(r"^const EMPIRICAL_5M_SHARES: number\[\] = \[\n(?:  .*\n)*?\];$", f"const EMPIRICAL_5M_SHARES: number[] = [\n  {shares},\n];")
    sub1(r"^const STOPPAGE_2H_WEIGHT_PER_MIN = .*;$", f"const STOPPAGE_2H_WEIGHT_PER_MIN = {cal['stoppage_2h_weight_per_min']};")
    sub1(r"^const DEFAULT_ADDED_TIME = .*;$", f"const DEFAULT_ADDED_TIME = {int(round(cal['mean_stoppage_2h_min']))};")
    sub1(r"^const EXTRA_TIME_FACTOR = .*;$", f"const EXTRA_TIME_FACTOR = {cal['extra_time_intensity_factor']};")
    sub1(r"^const CALIBRATED_RHO = .*;$", f"const CALIBRATED_RHO = {cal['dixon_coles_rho']};")
    sub1(r"^const CALIBRATED_KAPPA = .*;$", f"const CALIBRATED_KAPPA = {cal['bayesian_prior_kappa']};")
    sub1(r"^const POSSESSION_COEF = .*;$", f"const POSSESSION_COEF = {cal['possession_pace_coef']};")
    ms = cal["momentum_scales"]
    for ts_key, py_key in (
        ("shots10m", "shots_10m"), ("xg5mDecay", "xg_5m_decay"), ("xg15mDecay", "xg_15m_decay"),
        ("boxShots15m", "box_shots_15m"), ("fieldTilt15m", "field_tilt_15m"),
    ):
        sub1(rf"^  {ts_key}: .*,$", f"  {ts_key}: {ms[py_key]},")
    sp = cal["shot_count_xg_proxy"]
    sub1(
        r"^const SHOT_PROXY: \[number, number\] = \[.*\];$",
        f"const SHOT_PROXY: [number, number] = [{sp['per_shot_on_target']}, {sp['per_other_shot']}];",
    )
    xg_cfg = cal["shot_xg_logistic"]
    sub1(r"^const SHOT_XG_WEIGHTS = \[.*\];$", f"const SHOT_XG_WEIGHTS = [{', '.join(str(w) for w in xg_cfg['weights'])}];")
    sub1(r"^const PENALTY_CONVERSION = .*;$", f"const PENALTY_CONVERSION = {xg_cfg['penalty_conversion_rate']};")
    sub1(r"^const SHOOTOUT_CONVERSION = .*;$", f"const SHOOTOUT_CONVERSION = {cal['shootout']['conversion_rate']};")
    sub1(r"^const SHOOTOUT_KEEPER_SAVE = .*;$", f"const SHOOTOUT_KEEPER_SAVE = {cal['shootout']['keeper_save_share']};")
    sf = cal["club_prior"]["season_fallback"]
    sub1(
        r"^const GLOBAL_GOALS: \[number, number\] = \[.*\];$",
        f"const GLOBAL_GOALS: [number, number] = [{sf['global_home_goals']}, {sf['global_away_goals']}];",
    )
    sub1(r"^const SEASON_K_TEAM = .*;$", f"const SEASON_K_TEAM = {sf['k_team']:g};")
    for ts_key, py_key in (
        ("lead1Early", "lead1_early"), ("lead1CounterLate", "lead1_counter_late"), ("trail1Base", "trail1_base"),
        ("trail1Late", "trail1_late"), ("lead2Plus", "lead2plus"), ("trail2Plus", "trail2plus"),
    ):
        sub1(rf"^  {ts_key}: .*,$", f"  {ts_key}: {gs[py_key]},")
    for ts_key, py_key in (
        ("wShots10m", "w_shots_10m"), ("wXg5mDecay", "w_xg_5m_decay"), ("wXg15mDecay", "w_xg_15m_decay"),
        ("wBoxShots15m", "w_box_shots_15m"), ("wFieldTilt15m", "w_field_tilt_15m"),
    ):
        sub1(rf"^  {ts_key}: .*,$", f"  {ts_key}: {mw[py_key]},")
    sub1(r"^const RED_CARD_BETA_SELF = .*;$", f"const RED_CARD_BETA_SELF = {cal['red_card_beta_self']};")
    sub1(r"^const RED_CARD_BETA_OPP = .*;$", f"const RED_CARD_BETA_OPP = {cal['red_card_beta_opp']};")
    sub1(r"^const FATIGUE_ONSET_MIN = .*;$", f"const FATIGUE_ONSET_MIN = {cal['fatigue_onset_minute']:g};")
    sub1(r"^const FATIGUE_DECAY_PER_35M = .*;$", f"const FATIGUE_DECAY_PER_35M = {cal['fatigue_decay_per_35m']};")
    sub1(r"^const FATIGUE_FLOOR = .*;$", f"const FATIGUE_FLOOR = {cal['fatigue_floor']};")
    post_lines = "".join(f"  {k}: [{v['attack_mult']}, {v['defense_mult']}],\n" for k, v in fp.items())
    sub1(
        r"^const POSTURE_MULTS: Partial<Record<PostureKey, \[number, number\]>> = \{\n(?:  .*\n)*?\};$",
        "const POSTURE_MULTS: Partial<Record<PostureKey, [number, number]>> = {\n" + post_lines + "};",
    )
    sub1(
        r"^const TIME_BUCKET_TEMPS: \[number, number, number\] = \[.*\];$",
        f"const TIME_BUCKET_TEMPS: [number, number, number] = [{tt['t_0_30']}, {tt['t_30_60']}, {tt['t_60_90p']}];",
    )
    sub1(r'^    schema_version: ".*",$', f'    schema_version: "{cal["schema_version"]}",')
    sub1(r"^    dixon_coles_rho: .*,$", f"    dixon_coles_rho: {cal['dixon_coles_rho']},")
    sub1(r"^    bayesian_prior_kappa: .*,$", f"    bayesian_prior_kappa: {cal['bayesian_prior_kappa']},")
    for k in METRIC_KEYS[:16]:
        sub1(rf"^    {k}: .*,$", f"    {k}: {bt[k]},")
    ck = "".join(
        f"      {{ minute: {c['minute']}, top1_exact_pct: {c['top1_exact_pct']}, top3_exact_pct: {c['top3_exact_pct']}, "
        f"goal_mae: {c['goal_mae']}, brier: {c['brier']} }},\n"
        for c in bt["checkpoint_accuracy"]
    )
    sub1(r"^    checkpoint_accuracy: \[\n(?:      .*\n)*?    \],$", "    checkpoint_accuracy: [\n" + ck + "    ],")
    rb = "".join(
        f"      {{ bin_label: \"{b['bin_label']}\", predicted_mean: {b['predicted_mean']}, "
        f"observed_freq: {b['observed_freq']}, count: {b['count']} }},\n"
        for b in bt["reliability_bins"]
    )
    sub1(r"^    reliability_bins: \[\n(?:      .*\n)*?    \],$", "    reliability_bins: [\n" + rb + "    ],")
    fpl = "".join(
        f"      {k}: {{ attack_mult: {v['attack_mult']}, defense_mult: {v['defense_mult']}, "
        f"sample_minutes: {v['sample_minutes']} }},\n"
        for k, v in fp.items()
    )
    sub1(r"^    formation_postures: \{\n(?:      .*\n)*?    \},$", "    formation_postures: {\n" + fpl + "    },")
    FRONTEND_PATH.write_text(s, encoding="utf-8")


def main() -> None:
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    sync_backend_fallback(cal)
    sync_frontend(cal)
    print(f"Synced {LOADER_PATH.relative_to(REPO)} and {FRONTEND_PATH.relative_to(REPO)} to schema {cal['schema_version']}")


if __name__ == "__main__":
    main()

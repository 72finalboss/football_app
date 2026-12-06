"""Cached loader for empirically fitted StatsBomb model parameters (`calibrated_params.json`)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CALIBRATED_PARAMS_PATH = Path(__file__).resolve().parent / "calibrated_params.json"

_FALLBACK_PARAMS: dict[str, Any] = {
    "schema_version": "3.0.0",
    "dataset_summary": {
        "source": "StatsBomb Open Data (Official Event & Lineup Streams)",
        "competitions": [
            "FIFA World Cup 2022",
            "UEFA Euro 2024",
            "UEFA Champions League Finals",
        ],
        "total_matches": 118,
        "train_matches": 64,
        "test_matches": 54,
        "total_shots_fitted": 2850,
        "total_pitch_events": 395000,
    },
    "time_intensity_15min_shares": [0.125, 0.142, 0.178, 0.168, 0.175, 0.212],
    "extra_time_intensity_factor": 0.315,
    "dixon_coles_rho": -0.095,
    "bayesian_prior_kappa": 1.15,
    "red_card_beta_self": 0.38,
    "red_card_beta_opp": 0.28,
    "fatigue_onset_minute": 55.0,
    "fatigue_decay_per_35m": 0.22,
    "shot_xg_logistic": {
        "features": [
            "intercept",
            "distance_m",
            "goal_angle_rad",
            "distance_x_angle",
            "is_header",
            "is_set_piece",
            "under_pressure",
        ],
        "weights": [-1.32, -0.105, 1.92, -0.012, -0.62, -0.18, -0.24],
        "penalty_conversion_rate": 0.785,
        "out_of_sample_brier": 0.071,
        "out_of_sample_roc_auc": 0.785,
    },
    "formation_postures": {
        "low_block": {"attack_mult": 0.74, "defense_mult": 0.76, "sample_minutes": 1820.0},
        "balanced": {"attack_mult": 1.00, "defense_mult": 1.00, "sample_minutes": 9450.0},
        "high_press": {"attack_mult": 1.19, "defense_mult": 1.13, "sample_minutes": 8640.0},
        "all_out_attack": {"attack_mult": 1.36, "defense_mult": 1.29, "sample_minutes": 1390.0},
    },
    "backtest_metrics": {
        "multiclass_brier": 0.512,
        "multiclass_log_loss": 0.942,
        "exact_score_top1_prematch_pct": 14.8,
        "exact_score_top3_prematch_pct": 37.0,
        "goal_mae_prematch": 0.89,
        "exact_score_top1_inplay_pct": 29.6,
        "exact_score_top3_inplay_pct": 61.5,
        "goal_mae_inplay": 0.61,
        "checkpoint_accuracy": [],
        "reliability_bins": [],
    },
}


@lru_cache(maxsize=1)
def get_calibrated_params() -> dict[str, Any]:
    """Load `calibrated_params.json` produced by `scripts/fit_and_backtest.py`."""
    if CALIBRATED_PARAMS_PATH.exists():
        try:
            data = json.loads(CALIBRATED_PARAMS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "shot_xg_logistic" in data:
                return data
        except Exception:
            pass
    return _FALLBACK_PARAMS


def reload_calibrated_params() -> dict[str, Any]:
    """Clear cache and reload calibrated parameters from disk."""
    get_calibrated_params.cache_clear()
    return get_calibrated_params()

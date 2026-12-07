"""Cached loader for empirically fitted StatsBomb model parameters (`calibrated_params.json`)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CALIBRATED_PARAMS_PATH = Path(__file__).resolve().parent / "calibrated_params.json"

_FALLBACK_PARAMS: dict[str, Any] = {
    "schema_version": "3.1.0",
    "dataset_summary": {
        "source": "Hudl / StatsBomb Open Data (Official Event & Lineup Streams)",
        "competitions": [
            "Premier League 2015/2016",
            "La Liga 2015/2016",
            "Serie A 2015/2016",
            "1. Bundesliga 2015/2016",
            "Ligue 1 2015/2016",
            "FIFA World Cup 2018",
            "UEFA Euro 2020",
            "FIFA World Cup 2022",
            "1. Bundesliga 2023/2024 (Bayer Leverkusen)",
            "Premier League 2003/2004 (Arsenal Invincibles)",
            "UEFA Euro 2024",
            "CONMEBOL Copa America 2024",
            "Africa Cup of Nations 2023",
            "UEFA Champions League 2004/05 Final",
            "UEFA Champions League 2017/18 Final",
            "UEFA Champions League 2018/19 Final",
        ],
        "total_matches": 1940,
        "train_matches": 1802,
        "test_matches": 138,
        "total_shots_fitted": 47750,
        "total_pitch_events": 6821452,
    },
    "time_intensity_15min_shares": [0.1278, 0.1399, 0.169, 0.1686, 0.1661, 0.2286],
    "extra_time_intensity_factor": 0.2288,
    "dixon_coles_rho": -0.071,
    "bayesian_prior_kappa": 0.45,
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
        "weights": [-1.26544, -0.1346, 1.34875, 0.07689, -1.2789, 0.99238, -0.24515],
        "penalty_conversion_rate": 0.7482,
        "out_of_sample_brier": 0.0707,
        "out_of_sample_roc_auc": 0.7411,
        "out_of_sample_pr_auc": 0.2311,
        "out_of_sample_f1_max": 0.2837,
    },
    "formation_postures": {
        "low_block": {"attack_mult": 0.84, "defense_mult": 0.86, "sample_minutes": 32115.3},
        "balanced": {"attack_mult": 1.0, "defense_mult": 1.0, "sample_minutes": 191543.6},
        "high_press": {"attack_mult": 1.12, "defense_mult": 1.07, "sample_minutes": 125535.1},
        "all_out_attack": {"attack_mult": 1.3637, "defense_mult": 1.2894, "sample_minutes": 6.0},
    },
    "backtest_metrics": {
        "multiclass_brier": 0.5343,
        "multiclass_log_loss": 0.885,
        "rps_overall": 0.1571,
        "rps_inplay": 0.1473,
        "macro_f1_overall": 0.5557,
        "weighted_f1_overall": 0.5557,
        "macro_roc_auc_overall": 0.7662,
        "macro_f1_inplay": 0.5889,
        "macro_roc_auc_inplay": 0.7899,
        "calibration_ece": 0.0241,
        "exact_score_top1_prematch_pct": 18.84,
        "exact_score_top3_prematch_pct": 41.3,
        "goal_mae_prematch": 0.8352,
        "exact_score_top1_inplay_pct": 29.71,
        "exact_score_top3_inplay_pct": 64.64,
        "goal_mae_inplay": 0.6381,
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

"""Cached loader for empirically fitted StatsBomb model parameters (`calibrated_params.json`)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CALIBRATED_PARAMS_PATH = Path(__file__).resolve().parent / "calibrated_params.json"

_FALLBACK_PARAMS: dict[str, Any] = {
    "schema_version": "3.2.0",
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
    "time_intensity_15min_shares": [0.13344, 0.14848, 0.17924, 0.17738, 0.17623, 0.18525],
    "time_intensity_5min_shares": [
        0.03747, 0.0481, 0.04787, 0.05065, 0.04903, 0.0488,
        0.05389, 0.04949, 0.07586, 0.05342, 0.05828, 0.06568,
        0.05759, 0.05944, 0.0592, 0.0599, 0.06568, 0.05967,
    ],
    "stoppage_1h_goal_share": 0.0182,
    "stoppage_2h_goal_share": 0.0522,
    "mean_stoppage_1h_min": 1.46,
    "mean_stoppage_2h_min": 4.01,
    "stoppage_2h_weight_per_min": 0.01373,
    "extra_time_intensity_factor": 0.2288,
    "dixon_coles_rho": -0.071,
    "bayesian_prior_kappa": 0.3575,
    "game_state_params": {
        "lead1_early": -0.073,
        "lead1_counter_late": 0.0034,
        "trail1_base": 0.1014,
        "trail1_late": 0.004,
        "lead2plus": -0.0341,
        "trail2plus": 0.1619,
    },
    "momentum_weights": {
        "w_shots_10m": 0.0422,
        "w_xg_5m_decay": 0.0095,
        "w_xg_15m_decay": 0.0147,
        "w_box_shots_15m": 0.0444,
        "w_field_tilt_15m": 0.119,
    },
    "time_bucket_temperatures": {
        "t_0_30": 0.9123,
        "t_30_60": 0.9548,
        "t_60_90p": 0.9988,
    },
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
        "multiclass_brier": 0.5309,
        "multiclass_log_loss": 0.8787,
        "rps_overall": 0.1564,
        "rps_inplay": 0.1465,
        "macro_f1_overall": 0.569,
        "weighted_f1_overall": 0.569,
        "macro_roc_auc_overall": 0.7665,
        "macro_f1_inplay": 0.6007,
        "macro_roc_auc_inplay": 0.7904,
        "calibration_ece": 0.024,
        "exact_score_top1_prematch_pct": 18.84,
        "exact_score_top3_prematch_pct": 41.3,
        "goal_mae_prematch": 0.8352,
        "exact_score_top1_inplay_pct": 30.0,
        "exact_score_top3_inplay_pct": 64.64,
        "goal_mae_inplay": 0.6296,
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

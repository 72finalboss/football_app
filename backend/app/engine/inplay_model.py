"""The in-play goal-rate model, written once and used by the fit (`scripts/fit_and_backtest.py`), its holdout
evaluation and the live engine, so what is served is exactly what was fitted. (The offline frontend engine mirrors it;
`scripts/sync_offline_engine.py` copies the fitted numbers and the golden fixtures its parity test replays.)

Remaining-goal rate for a side = pre-match rate x time share left x red-card factor x game-state factor x live factor.

Live factor (Gamma-Poisson conjugate update of the full-match rate):
    rate_post = (lambda_pre + kappa * xG * m) / (1 + kappa * elapsed_share)
with m = exp(possession_coef * possession_edge + momentum_tilt). At kick-off (elapsed 0, xG 0) it equals the
pre-match rate exactly; kappa (data weight) is fitted, as are the possession and momentum coefficients. Momentum
inputs are standardised by their spread on the training minutes (tanh(diff / sd)). Every effect is exponential, so
rates stay positive without clipping.

Game-state factor: exp(effect) for the leading / trailing side, by goal difference (1 or 2+). The one-goal effects
change linearly over the last 25 minutes of regulation ("late" share 0 -> 1 from 65' to 90'); that knot is a
structural choice of this model (like choosing a basis), not a fitted number.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

MOMENTUM_FEATURES: tuple[str, ...] = ("shots_10m", "xg_5m_decay", "xg_15m_decay", "box_shots_15m", "field_tilt_15m")
MOMENTUM_WEIGHT_KEYS: tuple[str, ...] = tuple(f"w_{f}" for f in MOMENTUM_FEATURES)
GAME_STATE_KEYS: tuple[str, ...] = (
    "lead1_early",
    "lead1_counter_late",
    "trail1_base",
    "trail1_late",
    "lead2plus",
    "trail2plus",
)
LATE_START_MINUTE = 65.0
LATE_SPAN_MINUTES = 25.0

# Momentum feature definitions (time scales of "recent" play; their weights are fitted, these are not):
# shots in the last 10', xG with exponential decay over 5' and 15', box shots and final-third entry share
# over the last 15'.
SHOT_WINDOW_MIN = 10.0
XG_FAST_DECAY_MIN = 5.0
XG_SLOW_DECAY_MIN = 15.0
BOX_WINDOW_MIN = 15.0
TILT_WINDOW_MIN = 15


def field_tilt_share(home_entries: float, away_entries: float) -> float:
    """Home share of final-third entries in the window; 0.5 (no edge) when there were none."""
    tot = float(home_entries) + float(away_entries)
    return float(home_entries) / tot if tot > 0 else 0.5


def late_share(minute: Any) -> Any:
    return np.clip((np.asarray(minute, dtype=np.float64) - LATE_START_MINUTE) / LATE_SPAN_MINUTES, 0.0, 1.0)


def momentum_tilt(diffs: Any, weights: Sequence[float], scales: Sequence[float]) -> Any:
    """sum_i w_i * tanh(diff_i / sd_i); `diffs` has the 5 momentum differences (home - away) on its last axis.
    Field tilt enters as (home share - 0.5)."""
    d = np.asarray(diffs, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    s = np.asarray(scales, dtype=np.float64)
    return np.sum(w * np.tanh(d / s), axis=-1)


def live_factor(lam_pre: Any, xg: Any, elapsed_share: Any, kappa: float, log_mult: Any) -> Any:
    """Posterior / prior ratio of a side's full-match rate after observing `xg` over `elapsed_share` of the match;
    `log_mult` = +/-(possession_coef * possession_edge + tilt) for home / away."""
    lam = np.asarray(lam_pre, dtype=np.float64)
    post = (lam + kappa * np.asarray(xg, dtype=np.float64) * np.exp(log_mult)) / (
        1.0 + kappa * np.asarray(elapsed_share, dtype=np.float64)
    )
    return post / lam


def game_state_factors(goal_diff: Any, minute: Any, gs: Sequence[float]) -> tuple[Any, Any]:
    """(home factor, away factor) for the current goal difference (home - away)."""
    diff = np.asarray(goal_diff)
    lr = late_share(minute)
    lead1 = np.exp(gs[0] * (1.0 - lr) + gs[1] * lr)
    trail1 = np.exp(gs[2] + gs[3] * lr)
    lead2 = np.exp(gs[4] + 0.0 * lr)
    trail2 = np.exp(gs[5] + 0.0 * lr)
    one = np.ones_like(lr)
    home = np.where(diff == 0, one, np.where(diff == 1, lead1, np.where(diff == -1, trail1, np.where(diff >= 2, lead2, trail2))))
    away = np.where(diff == 0, one, np.where(diff == -1, lead1, np.where(diff == 1, trail1, np.where(diff <= -2, lead2, trail2))))
    return home, away


def params_from_calibration(cal: Mapping[str, Any]) -> dict[str, Any]:
    """Fitted in-play parameters from calibrated_params.json (KeyError if the file predates this model)."""
    mw = cal["momentum_weights"]
    ms = cal["momentum_scales"]
    gs = cal["game_state_params"]
    return {
        "kappa": float(cal["bayesian_prior_kappa"]),
        "possession_coef": float(cal["possession_pace_coef"]),
        "momentum_weights": [float(mw[k]) for k in MOMENTUM_WEIGHT_KEYS],
        "momentum_scales": [float(ms[f]) for f in MOMENTUM_FEATURES],
        "game_state": [float(gs[k]) for k in GAME_STATE_KEYS],
    }

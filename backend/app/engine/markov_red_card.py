"""Red-card arrival as a continuous-time Markov chain over the four dismissal states.

(The red-card effect on scoring rates is part of the in-play model, `inplay_model.py`.)
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

from app.engine.fitted_params import get_fitted_params


def ctmc_red_card_transition_matrix(
    delta_minutes: float,
    hazard_home_per_min: float | None = None,
    hazard_away_per_min: float | None = None,
) -> np.ndarray:
    """
    Continuous-Time Markov Chain (CTMC) transition matrix P(dt) = expm(Q * dt)
    over 4 dismissal states: (0,0), (1+,0), (0,1+), (1+,1+).
    """
    dt = max(0.0, delta_minutes)
    fit = get_fitted_params().red_card_fit
    h_h = max(0.0, fit.hazard_home_per_min if hazard_home_per_min is None else hazard_home_per_min)
    h_a = max(0.0, fit.hazard_away_per_min if hazard_away_per_min is None else hazard_away_per_min)
    q_mat = np.array(
        [
            [-(h_h + h_a), h_h, h_a, 0.0],
            [0.0, -h_a, 0.0, h_a],
            [0.0, 0.0, -h_h, h_h],
            [0.0, 0.0, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    return expm(q_mat * dt)

"""StatsBomb-calibrated time-remaining intensity curve, Red-Card Markov modulator, and Game-State factors."""

from __future__ import annotations

import math

import numpy as np
from scipy.linalg import expm

from app.engine.calibration_loader import get_calibrated_params


def get_empirical_15min_bands() -> tuple[tuple[float, float, float], ...]:
    """Return 15-minute goal arrival bands fitted on StatsBomb Open Data (`calibrated_params.json`)."""
    shares = get_calibrated_params().get(
        "time_intensity_15min_shares",
        [0.1119, 0.1322, 0.1695, 0.1729, 0.1661, 0.2475],
    )
    tot = sum(float(x) for x in shares) or 1.0
    norm = [float(x) / tot for x in shares]
    return tuple((idx * 15.0, (idx + 1) * 15.0, norm[idx]) for idx in range(6))


def phi_time(
    minute: float,
    total_minutes: int = 90,
    added_time: int = 0,
) -> float:
    """
    Compute remaining goal-intensity fraction phi_time(t, T) = int_t^T w(u)du / int_0^T w(u)du.

    Satisfies:
    - phi_time(0, 90, 0) == 1.00
    - phi_time(45, 90, 0) == 2nd-half empirical share (~0.5865 from StatsBomb calibration)
    - phi_time(T, total_minutes, added_time) == 0.00
    - Strictly decreasing for t in [0, T].
    """
    reg_end = float(max(1, total_minutes))
    extra = float(max(0, added_time))
    full_end = reg_end + extra

    t = float(minute)
    if t >= full_end:
        return 0.0
    if t <= 0.0:
        return 1.0

    bands = get_empirical_15min_bands()
    late_per_min = bands[5][2] / 15.0

    scale = reg_end / 90.0
    total_weight = 1.0 + late_per_min * (extra / scale)

    remaining_weight = 0.0
    for band_start_90, band_end_90, band_share in bands:
        b_start = band_start_90 * scale
        b_end = band_end_90 * scale
        if t < b_end:
            active_start = max(t, b_start)
            remaining_weight += band_share * ((b_end - active_start) / (b_end - b_start))

    if extra > 0.0 and t < full_end:
        stoppage_start = max(t, reg_end)
        remaining_weight += late_per_min * ((full_end - stoppage_start) / scale)

    return max(0.0, min(1.0, remaining_weight / total_weight))


def phi_time_interval(
    minute_start: float,
    minute_end: float,
    total_minutes: int = 90,
    added_time: int = 0,
) -> float:
    """Integrated goal-intensity fraction over [minute_start, minute_end]."""
    if minute_end <= minute_start:
        return 0.0
    return max(
        0.0,
        phi_time(minute_start, total_minutes=total_minutes, added_time=added_time)
        - phi_time(minute_end, total_minutes=total_minutes, added_time=added_time),
    )


def red_card_multiplier(
    home_reds: int,
    away_reds: int,
    beta_self: float | None = None,
    beta_opp: float | None = None,
) -> tuple[float, float]:
    """
    Compute Markov state scoring-rate multipliers (gamma_H, gamma_A) for red cards:
      gamma_H = exp(-beta_self * r_H + beta_opp * r_A)
      gamma_A = exp(-beta_self * r_A + beta_opp * r_H)
    """
    cal = get_calibrated_params()
    b_self = float(cal.get("red_card_beta_self", 0.38)) if beta_self is None else float(beta_self)
    b_opp = float(cal.get("red_card_beta_opp", 0.28)) if beta_opp is None else float(beta_opp)
    r_h = max(0, int(home_reds))
    r_a = max(0, int(away_reds))
    gamma_home = math.exp(-b_self * r_h + b_opp * r_a)
    gamma_away = math.exp(-b_self * r_a + b_opp * r_h)
    return gamma_home, gamma_away


def ctmc_red_card_transition_matrix(
    delta_minutes: float,
    hazard_home_per_min: float = 0.0012,
    hazard_away_per_min: float = 0.0014,
) -> np.ndarray:
    """
    Continuous-Time Markov Chain (CTMC) transition matrix P(dt) = expm(Q * dt)
    over 4 dismissal states: (0,0), (1+,0), (0,1+), (1+,1+).
    """
    dt = max(0.0, float(delta_minutes))
    h_h = max(0.0, hazard_home_per_min)
    h_a = max(0.0, hazard_away_per_min)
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


def game_state_multiplier(
    home_goals: int,
    away_goals: int,
    minute: float,
    total_minutes: int = 90,
    added_time: int = 0,
) -> tuple[float, float]:
    """
    Dixon-Robinson tactical score-state modulator (psi_H, psi_A).

    When a team trails, attacking urgency rises progressively into the second half
    while the leading side shifts modestly toward game management / counter-attacking.
    """
    diff = int(home_goals) - int(away_goals)
    if diff == 0:
        return 1.0, 1.0

    full_end = float(max(1, total_minutes + max(0, added_time)))
    progress = min(1.0, max(0.0, float(minute) / full_end))
    capped_diff = min(abs(diff), 2)

    lead_factor = max(0.76, 1.0 - (0.03 + 0.05 * progress) * capped_diff)
    trail_factor = min(1.30, 1.0 + (0.06 + 0.08 * progress) * capped_diff)

    if diff > 0:
        return lead_factor, trail_factor
    return trail_factor, lead_factor

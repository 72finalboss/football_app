"""StatsBomb-calibrated time-remaining intensity curve, Red-Card Markov modulator, and Game-State factors."""

from __future__ import annotations

import math

import numpy as np
from scipy.linalg import expm

from app.engine.calibration_loader import get_calibrated_params
from app.engine.inplay_model import game_state_factors, params_from_calibration


def get_empirical_15min_bands() -> tuple[tuple[float, float, float], ...]:
    """Return 15-minute goal arrival bands fitted on StatsBomb Open Data (`calibrated_params.json`)."""
    shares = get_calibrated_params()["time_intensity_15min_shares"]
    tot = sum(float(x) for x in shares) or 1.0
    norm = [float(x) / tot for x in shares]
    return tuple((idx * 15.0, (idx + 1) * 15.0, norm[idx]) for idx in range(6))


def get_empirical_5min_bands() -> tuple[tuple[float, float, float], ...]:
    """
    Return 18 empirical 5-minute regular-time goal shares (0'–90', with 45'+ folded into 40'–45')
    fitted on StatsBomb Open Data (`calibrated_params.json`), falling back smoothly to 15-minute bands.
    """
    cal = get_calibrated_params()
    shares_5m = cal.get("time_intensity_5min_shares")
    if isinstance(shares_5m, list) and len(shares_5m) == 18:
        tot = sum(float(x) for x in shares_5m) or 1.0
        norm = [float(x) / tot for x in shares_5m]
        return tuple((idx * 5.0, (idx + 1) * 5.0, norm[idx]) for idx in range(18))

    # Graceful fallback: split each 15-minute band uniformly into three 5-minute sub-bands
    bands_15 = get_empirical_15min_bands()
    out: list[tuple[float, float, float]] = []
    for idx, (_s, _e, sh) in enumerate(bands_15):
        sub = sh / 3.0
        for j in range(3):
            b0 = idx * 15.0 + j * 5.0
            out.append((b0, b0 + 5.0, sub))
    return tuple(out)


def phi_time(
    minute: float,
    total_minutes: int = 90,
    added_time: int = 0,
) -> float:
    """
    Compute remaining goal-intensity fraction phi_time(t, T) = int_t^T w(u)du / int_0^T w(u)du
    using the 18-band 5-minute empirical StatsBomb CDF plus dedicated empirical 90'+ stoppage-time
    intensity (`stoppage_2h_weight_per_min`, avoiding double-counting 90'+ inside 75'–90').

    Satisfies:
    - phi_time(0, 90, 0) == 1.00
    - phi_time(45, 90, 0) == 2nd-half empirical share from StatsBomb calibration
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

    bands = get_empirical_5min_bands()
    cal = get_calibrated_params()
    stop_2h_per_min = float(cal["stoppage_2h_weight_per_min"])

    scale = reg_end / 90.0
    total_weight = 1.0 + stop_2h_per_min * (extra / scale)

    remaining_weight = 0.0
    for band_start_90, band_end_90, band_share in bands:
        b_start = band_start_90 * scale
        b_end = band_end_90 * scale
        if t < b_end:
            active_start = max(t, b_start)
            remaining_weight += band_share * ((b_end - active_start) / (b_end - b_start))

    if extra > 0.0 and t < full_end:
        stoppage_start = max(t, reg_end)
        remaining_weight += stop_2h_per_min * ((full_end - stoppage_start) / scale)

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
    b_self = float(cal["red_card_beta_self"]) if beta_self is None else float(beta_self)
    b_opp = float(cal["red_card_beta_opp"]) if beta_opp is None else float(beta_opp)
    r_h = max(0, int(home_reds))
    r_a = max(0, int(away_reds))
    gamma_home = math.exp(-b_self * r_h + b_opp * r_a)
    gamma_away = math.exp(-b_self * r_a + b_opp * r_h)
    return gamma_home, gamma_away


def ctmc_red_card_transition_matrix(
    delta_minutes: float,
    hazard_home_per_min: float | None = None,
    hazard_away_per_min: float | None = None,
) -> np.ndarray:
    """
    Continuous-Time Markov Chain (CTMC) transition matrix P(dt) = expm(Q * dt)
    over 4 dismissal states: (0,0), (1+,0), (0,1+), (1+,1+).
    """
    dt = max(0.0, float(delta_minutes))
    fit = get_calibrated_params().get("red_card_fit") or {}
    h_h = max(0.0, float(fit.get("hazard_home_per_min", 0.0)) if hazard_home_per_min is None else hazard_home_per_min)
    h_a = max(0.0, float(fit.get("hazard_away_per_min", 0.0)) if hazard_away_per_min is None else hazard_away_per_min)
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
    GroupKFold-calibrated score-state factors (psi_H, psi_A) = exp(fitted effect) for the side leading / trailing:
    one-goal lead / deficit effects blend linearly from their early values (`lead1_early`, `trail1_base`) before 65'
    to their late values (`lead1_counter_late`, `trail1_base + trail1_late`) at 90'; 2+-goal margins have constant
    effects (`lead2plus`, `trail2plus`). Signs and sizes are whatever the training matches show.
    """
    diff = int(home_goals) - int(away_goals)
    if diff == 0:
        return 1.0, 1.0
    gs = params_from_calibration(get_calibrated_params())["game_state"]
    f_h, f_a = game_state_factors(diff, float(minute), gs)
    return float(f_h), float(f_a)

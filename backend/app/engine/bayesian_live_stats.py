"""StatsBomb-calibrated Empirical-Bayes live updater and Pure Event-Driven Attack Momentum Wave."""

from __future__ import annotations

import math
from typing import Any

from app.engine.calibration_loader import get_calibrated_params
from app.engine.markov_red_card import phi_time
from app.schemas.analytics_schema import (
    BayesianAdjustmentSummary,
    MomentumBarPoint,
    ShotEvent,
)
from app.schemas.match_schema import LiveTacticalStats, MatchEvent

_MIN_MULTIPLIER: float = 0.65
_MAX_MULTIPLIER: float = 1.50


def _has_meaningful_stats(stats: LiveTacticalStats | None) -> bool:
    if stats is None:
        return False
    return (
        stats.home_xg > 0.0
        or stats.away_xg > 0.0
        or stats.home_shots > 0
        or stats.away_shots > 0
        or stats.home_dangerous_attacks > 0
        or stats.away_dangerous_attacks > 0
    )


def compute_bayesian_lambda_multipliers(
    lambda_home_pre: float,
    lambda_away_pre: float,
    minute: float,
    live_stats: LiveTacticalStats | None,
    total_minutes: int = 90,
    added_time: int = 0,
) -> tuple[float, float, float]:
    """
    Compute Empirical-Bayes posterior multipliers (mult_H, mult_A, live_weight)
    updating pre-match (lambda_H_pre, lambda_A_pre) using in-play match telemetry.

    Uses Gamma-Poisson conjugate shrinkage with kappa calibrated on StatsBomb Open Data:
      w_live = (kappa * phi_elapsed) / (1 + kappa * phi_elapsed)
      lambda_post = (1 - w_live) * lambda_pre + w_live * lambda_observed_pace
    clamped safely to [0.65, 1.50] relative to the pre-match prior.
    """
    if not _has_meaningful_stats(live_stats) or minute <= 3.0:
        return 1.0, 1.0, 0.0

    assert live_stats is not None
    cal = get_calibrated_params()
    kappa = float(cal.get("bayesian_prior_kappa", 0.75))

    phi_rem = phi_time(minute, total_minutes=total_minutes, added_time=added_time)
    phi_elapsed = max(0.05, 1.0 - phi_rem)

    obs_h_xg = live_stats.home_xg
    obs_a_xg = live_stats.away_xg

    proxy_h = (
        0.26 * live_stats.home_sot
        + 0.035 * max(0, live_stats.home_shots - live_stats.home_sot)
        + 0.20 * live_stats.home_big_chances
        + 0.012 * live_stats.home_dangerous_attacks
    )
    proxy_a = (
        0.26 * live_stats.away_sot
        + 0.035 * max(0, live_stats.away_shots - live_stats.away_sot)
        + 0.20 * live_stats.away_big_chances
        + 0.012 * live_stats.away_dangerous_attacks
    )

    if obs_h_xg > 0.0 or obs_a_xg > 0.0:
        signal_h = 0.72 * obs_h_xg + 0.28 * proxy_h
        signal_a = 0.72 * obs_a_xg + 0.28 * proxy_a
    else:
        signal_h = proxy_h
        signal_a = proxy_a

    pace_h = signal_h / phi_elapsed
    pace_a = signal_a / phi_elapsed

    poss_edge = (live_stats.home_possession - 50.0) / 100.0
    pace_h *= 1.0 + 0.12 * poss_edge
    pace_a *= 1.0 - 0.12 * poss_edge

    # GroupKFold-calibrated short-term momentum: 10m shots, 5m/15m decayed xG, 15m box shots & 15m Field Tilt
    # Gracefully degrades to neutral (0.0) for any telemetry fields omitted by ESPN live feeds.
    mw = cal.get("momentum_weights") or {}
    w_sh10 = float(mw.get("w_shots_10m", 0.0422))
    w_xg5 = float(mw.get("w_xg_5m_decay", 0.0095))
    w_xg15 = float(mw.get("w_xg_15m_decay", 0.0147))
    w_box15 = float(mw.get("w_box_shots_15m", 0.0444))
    w_ft15 = float(mw.get("w_field_tilt_15m", 0.119))

    micro_tilt = 0.0
    roll_diff = float(live_stats.home_shots_10m - live_stats.away_shots_10m)
    if roll_diff != 0.0:
        micro_tilt += w_sh10 * math.tanh(roll_diff / 4.0)
    xg5_diff = float(live_stats.home_xg_5m_decay - live_stats.away_xg_5m_decay)
    if xg5_diff != 0.0:
        micro_tilt += w_xg5 * math.tanh(xg5_diff / 0.65)
    xg15_diff = float(live_stats.home_xg_15m_decay - live_stats.away_xg_15m_decay)
    if xg15_diff != 0.0:
        micro_tilt += w_xg15 * math.tanh(xg15_diff / 1.10)
    box15_diff = float(live_stats.home_box_shots_15m - live_stats.away_box_shots_15m)
    if box15_diff != 0.0:
        micro_tilt += w_box15 * math.tanh(box15_diff / 3.0)
    if live_stats.home_field_tilt_15m is not None:
        ft_edge = float(live_stats.home_field_tilt_15m) - 0.5
        if abs(ft_edge) > 1e-6:
            micro_tilt += w_ft15 * math.tanh(ft_edge / 0.25)

    if micro_tilt != 0.0:
        micro_tilt = max(-0.22, min(0.22, micro_tilt))
        pace_h *= 1.0 + micro_tilt
        pace_a *= 1.0 - micro_tilt

    w_live = (kappa * phi_elapsed) / (1.0 + kappa * phi_elapsed)
    if minute < 15.0:
        w_live *= minute / 15.0

    post_h = (1.0 - w_live) * lambda_home_pre + w_live * pace_h
    post_a = (1.0 - w_live) * lambda_away_pre + w_live * pace_a

    mult_h = max(_MIN_MULTIPLIER, min(_MAX_MULTIPLIER, post_h / max(0.05, lambda_home_pre)))
    mult_a = max(_MIN_MULTIPLIER, min(_MAX_MULTIPLIER, post_a / max(0.05, lambda_away_pre)))
    return round(mult_h, 4), round(mult_a, 4), round(w_live, 4)


def summarize_bayesian_adjustment(
    lambda_home_pre: float,
    lambda_away_pre: float,
    minute: float,
    live_stats: LiveTacticalStats | None,
    home_team: str,
    away_team: str,
    total_minutes: int = 90,
    added_time: int = 0,
) -> BayesianAdjustmentSummary:
    """Return structured prior-vs-posterior Bayesian summary with bilingual explanation."""
    mult_h, mult_a, w_live = compute_bayesian_lambda_multipliers(
        lambda_home_pre=lambda_home_pre,
        lambda_away_pre=lambda_away_pre,
        minute=minute,
        live_stats=live_stats,
        total_minutes=total_minutes,
        added_time=added_time,
    )
    post_h = round(lambda_home_pre * mult_h, 3)
    post_a = round(lambda_away_pre * mult_a, 3)

    dh_pct = (mult_h - 1.0) * 100.0
    da_pct = (mult_a - 1.0) * 100.0
    if w_live < 0.03 or (abs(dh_pct) < 2.0 and abs(da_pct) < 2.0):
        sig_vi = "Thế trận sát với kỳ vọng đầu trận — mô hình giữ ổn định cường độ gốc."
        sig_en = "In-play tempo closely tracks pre-match priors — scoring rates remain steady."
    elif dh_pct - da_pct > 6.0:
        sig_vi = (
            f"{home_team} đang ép sân vượt kỳ vọng ({dh_pct:+.1f}% tốc độ ghi bàn hậu nghiệm) "
            f"dựa trên xG & áp lực dứt điểm thực tế."
        )
        sig_en = (
            f"{home_team} are outperforming pre-match priors ({dh_pct:+.1f}% posterior scoring rate) "
            f"driven by live xG & shot pressure."
        )
    elif da_pct - dh_pct > 6.0:
        sig_vi = (
            f"{away_team} đang tạo áp lực vượt trội so với kỳ vọng đầu trận ({da_pct:+.1f}% tốc độ ghi bàn hậu nghiệm)."
        )
        sig_en = f"{away_team} are generating superior live threat vs pre-match priors ({da_pct:+.1f}% posterior rate)."
    else:
        sig_vi = (
            f"Nhịp độ cả hai đội đều biến động ({home_team} {dh_pct:+.1f}%, {away_team} {da_pct:+.1f}%) "
            f"với trọng số dữ liệu trực tiếp {w_live * 100:.0f}%."
        )
        sig_en = (
            f"Live Bayesian tempo adjusted ({home_team} {dh_pct:+.1f}%, {away_team} {da_pct:+.1f}%) "
            f"with {w_live * 100:.0f}% in-play evidence weight."
        )

    return BayesianAdjustmentSummary(
        lambda_home_prior=round(lambda_home_pre, 3),
        lambda_away_prior=round(lambda_away_pre, 3),
        lambda_home_posterior=post_h,
        lambda_away_posterior=post_a,
        multiplier_home=mult_h,
        multiplier_away=mult_a,
        live_weight=w_live,
        signal_summary_vi=sig_vi,
        signal_summary_en=sig_en,
    )


def build_attack_momentum_wave(
    current_minute: float,
    shots: list[ShotEvent],
    events: list[MatchEvent],
    live_stats: LiveTacticalStats | None = None,
    home_team_seed: str = "",
    minute_telemetry: dict[str, dict[str, Any]] | None = None,
) -> list[MomentumBarPoint]:
    """
    Build minute-by-minute pure Event-Driven Attack Momentum bars in [-100, +100] across 1'..current_minute.

    Zero synthetic sine/cosine fillers: momentum is strictly a causal exponentially decayed
    impulse response of real shots (weighted by xG & outcome), real per-minute final-third entries,
    corners, pass territorial tilt, and red-card man-advantage pressure. Quiet minutes with zero
    recorded events decay smoothly toward 0.0.
    """
    _ = (live_stats, home_team_seed)  # Preserved for call-site signature compatibility
    end_min = max(1, int(round(current_minute)))
    telem = minute_telemetry or {}

    # Pre-compute instantaneous net impulse per integer minute
    raw_impulse: dict[int, float] = {m: 0.0 for m in range(1, end_min + 1)}

    for m in range(1, end_min + 1):
        mt = telem.get(str(m))
        if mt:
            h_f3 = int(mt.get("h_f3", 0))
            a_f3 = int(mt.get("a_f3", 0))
            h_cor = int(mt.get("h_cor", 0))
            a_cor = int(mt.get("a_cor", 0))
            h_p = int(mt.get("h_passes", 0))
            a_p = int(mt.get("a_passes", 0))
            tot_p = h_p + a_p
            pass_tilt = ((h_p - a_p) / tot_p) * 14.0 if tot_p >= 6 else 0.0
            raw_impulse[m] += (h_f3 - a_f3) * 9.5 + (h_cor - a_cor) * 16.0 + pass_tilt

    for sh in shots:
        if sh.minute > current_minute + 0.5:
            continue
        sh_m = max(1, min(end_min, int(math.ceil(sh.minute))))
        sign = 1.0 if sh.team == "home" else -1.0
        outcome_boost = 1.30 if sh.outcome == "goal" else (1.10 if sh.outcome == "saved" else 1.0)
        raw_impulse[sh_m] += sign * (24.0 + 96.0 * sh.xg) * outcome_boost

    bars: list[MomentumBarPoint] = []
    carry = 0.0
    decay_alpha = math.exp(-0.48)  # ~1.4-minute half-life causal exponential kernel

    for m in range(1, end_min + 1):
        carry = carry * decay_alpha + raw_impulse[m]
        red_shift = 0.0
        for ev in events:
            ev_t = ev.minute + ev.added_minute
            if ev.type == "red_card" and m >= ev_t:
                red_shift += -18.0 if ev.team == "home" else 18.0

        val = carry + red_shift
        if abs(val) < 0.05:
            val = 0.0
        clamped = max(-98.0, min(98.0, val))
        bars.append(MomentumBarPoint(minute=m, pressure=round(clamped, 1)))

    return bars

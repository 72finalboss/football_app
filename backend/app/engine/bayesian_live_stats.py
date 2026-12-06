"""Empirical-Bayes live-stats scoring-rate updater and Attack Momentum Wave builder."""

from __future__ import annotations

import math

from app.engine.markov_red_card import phi_time
from app.schemas.analytics_schema import (
    BayesianAdjustmentSummary,
    MomentumBarPoint,
    ShotEvent,
)
from app.schemas.match_schema import LiveTacticalStats, MatchEvent

_PRIOR_STRENGTH_KAPPA: float = 1.15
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

    Uses Gamma-Poisson conjugate shrinkage:
      w_live = (kappa * phi_elapsed) / (1 + kappa * phi_elapsed)
      lambda_post = (1 - w_live) * lambda_pre + w_live * lambda_observed_pace
    clamped safely to [0.65, 1.50] relative to the pre-match prior.
    """
    if not _has_meaningful_stats(live_stats) or minute <= 3.0:
        return 1.0, 1.0, 0.0

    assert live_stats is not None
    phi_rem = phi_time(minute, total_minutes=total_minutes, added_time=added_time)
    phi_elapsed = max(0.05, 1.0 - phi_rem)

    # Blend observed live xG, shots-on-target, big chances, and dangerous attacks into an xG-equivalent signal
    obs_h_xg = live_stats.home_xg
    obs_a_xg = live_stats.away_xg

    # Non-xG shot/pressure proxy (roughly 0.28 xG/SoT + 0.04 xG/off-target + 0.22 xG/big chance + 0.015/danger attack)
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
        signal_h = 0.68 * obs_h_xg + 0.32 * proxy_h
        signal_a = 0.68 * obs_a_xg + 0.32 * proxy_a
    else:
        signal_h = proxy_h
        signal_a = proxy_a

    # Convert elapsed observed signal to full-match 90-minute pace
    pace_h = signal_h / phi_elapsed
    pace_a = signal_a / phi_elapsed

    # Subtle possession dominance boost (small weight so counter-attacking sides aren't penalized harshly)
    poss_edge = (live_stats.home_possession - 50.0) / 100.0  # in [-0.45, +0.45]
    pace_h *= 1.0 + 0.14 * poss_edge
    pace_a *= 1.0 - 0.14 * poss_edge

    # Empirical-Bayes shrinkage weight grows smoothly as more match evidence accumulates
    w_live = (_PRIOR_STRENGTH_KAPPA * phi_elapsed) / (1.0 + _PRIOR_STRENGTH_KAPPA * phi_elapsed)
    # Damp early-match sample volatility before minute 15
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
    live_stats: LiveTacticalStats,
    home_team_seed: str = "",
) -> list[MomentumBarPoint]:
    """
    Build minute-by-minute Attack Momentum bars in [-100, +100] synchronized to 1'..current_minute.
    Positive bars indicate Home territorial/shot pressure; negative bars indicate Away pressure.
    """
    end_min = max(1, int(round(current_minute)))
    seed_val = sum(ord(ch) for ch in home_team_seed) % 31
    poss_bias = (live_stats.home_possession - 50.0) * 1.15

    bars: list[MomentumBarPoint] = []
    for m in range(1, end_min + 1):
        # Smooth organic possession & tactical wave
        wave = poss_bias * 0.45 + 22.0 * math.sin((m + seed_val) * 0.24) + 12.0 * math.cos((m + seed_val * 2) * 0.51)

        # Spike momentum around actual shots (Gaussian kernel across +/- 2 mins)
        for sh in shots:
            if sh.minute > current_minute + 0.5:
                continue
            dist = abs(sh.minute - m)
            if dist <= 2.5:
                sign = 1.0 if sh.team == "home" else -1.0
                weight = math.exp(-0.7 * dist * dist)
                impulse = (28.0 + 95.0 * sh.xg) * (1.25 if sh.outcome == "goal" else 1.0)
                wave += sign * impulse * weight

        # Red cards tilt ongoing momentum sharply toward the team with the man advantage
        for ev in events:
            ev_t = ev.minute + ev.added_minute
            if ev.type == "red_card" and m >= ev_t:
                wave += -24.0 if ev.team == "home" else 24.0

        clamped = max(-98.0, min(98.0, wave))
        bars.append(MomentumBarPoint(minute=m, pressure=round(clamped, 1)))

    return bars

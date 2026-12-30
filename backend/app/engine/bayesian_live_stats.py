"""The app's live statistics as the in-play model's evidence, the live-update summary, and the xG momentum chart.

The update itself lives in `inplay_model.py` (shared with the fit script); this module only turns the app's live
statistics into that model's inputs.
"""

from __future__ import annotations

import math
from typing import Any

from app.engine import inplay_model
from app.engine.fitted_params import get_fitted_params
from app.engine.match_timeline import XG_FAST_DECAY_MIN
from app.schemas.analytics_schema import (
    BayesianAdjustmentSummary,
    MomentumBarPoint,
    ShotEvent,
)
from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot

# Decay of the momentum chart: the model's own fast decayed-xG feature
MOMENTUM_CHART_DECAY_MIN = XG_FAST_DECAY_MIN


def _has_meaningful_stats(stats: LiveTacticalStats | None) -> bool:
    if stats is None:
        return False
    return stats.home_xg > 0.0 or stats.away_xg > 0.0 or stats.home_shots > 0 or stats.away_shots > 0


def xg_known(stats: LiveTacticalStats, score: MatchStateSnapshot) -> bool:
    """False when shots or goals were counted but the feed sent no xG (ESPN): its 0.00 then means unknown, and is not
    shown as a number."""
    if stats.home_xg > 0.0 or stats.away_xg > 0.0:
        return True
    return stats.home_shots + stats.away_shots + score.home_goals + score.away_goals == 0


def live_xg_signal(stats: LiveTacticalStats) -> tuple[float, float]:
    """xG so far for each side: the measured xG when the feed has it, otherwise the shot-count proxy fitted on
    StatsBomb team totals (xG ~ a * shots on target + b * other shots)."""
    if stats.home_xg > 0.0 or stats.away_xg > 0.0:
        return float(stats.home_xg), float(stats.away_xg)
    proxy = get_fitted_params().shot_count_xg_proxy
    a, b = proxy.per_shot_on_target, proxy.per_other_shot
    return (
        a * stats.home_sot + b * max(0, stats.home_shots - stats.home_sot),
        a * stats.away_sot + b * max(0, stats.away_shots - stats.away_sot),
    )


def live_evidence(stats: LiveTacticalStats | None) -> inplay_model.LiveEvidence | None:
    """The live statistics as the in-play model's evidence; None (no live update) until the feed has any xG or
    shots."""
    if not _has_meaningful_stats(stats):
        return None
    assert stats is not None
    xg_h, xg_a = live_xg_signal(stats)
    return inplay_model.LiveEvidence(
        xg_home=xg_h, xg_away=xg_a, possession_home=float(stats.home_possession), momentum_diffs=momentum_diffs(stats)
    )


def momentum_diffs(stats: LiveTacticalStats) -> list[float]:
    """The 5 momentum differences (home - away, `inplay_model.MOMENTUM_FEATURES` order; field tilt as home share -
    0.5, 0 when the feed has no per-minute counts)."""
    return [
        float(stats.home_shots_10m - stats.away_shots_10m),
        float(stats.home_xg_5m_decay - stats.away_xg_5m_decay),
        float(stats.home_xg_15m_decay - stats.away_xg_15m_decay),
        float(stats.home_box_shots_15m - stats.away_box_shots_15m),
        float(stats.home_field_tilt_15m) - 0.5 if stats.home_field_tilt_15m is not None else 0.0,
    ]


def compute_bayesian_lambda_multipliers(
    lambda_home_pre: float,
    lambda_away_pre: float,
    minute: float,
    live_stats: LiveTacticalStats | None,
    total_minutes: int = 90,
    added_time: int = 0,
) -> tuple[float, float, float]:
    """(home multiplier, away multiplier, weight of the live evidence) for the full-match scoring rates, rounded
    for display; see `inplay_model.LiveEvidence`. No live statistics -> (1, 1, 0)."""
    evidence = live_evidence(live_stats)
    if evidence is None:
        return 1.0, 1.0, 0.0
    prm = inplay_model.fitted()
    r = inplay_model.rates(
        prm, lambda_home_pre, lambda_away_pre, minute, 0, 0, 0, 0,
        total_minutes=total_minutes, added_time=added_time, live=evidence,
    )
    elapsed = 1.0 - float(r.phi)
    w_live = prm.kappa * elapsed / (1.0 + prm.kappa * elapsed)
    return round(float(r.live_home), 4), round(float(r.live_away), 4), round(w_live, 4)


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
    if w_live == 0.0:
        sig_vi = "Chưa có số liệu trực tiếp — mô hình giữ nguyên cường độ trước trận."
        sig_en = "No live statistics yet — the pre-match scoring rates are unchanged."
    elif dh_pct > max(da_pct, 0.0):
        # a feed without xG: the rates come from its shot counts (`live_xg_signal`)
        has_xg = live_stats is not None and (live_stats.home_xg > 0.0 or live_stats.away_xg > 0.0)
        sig_vi = (
            f"{home_team} đang ép sân vượt kỳ vọng ({dh_pct:+.1f}% tốc độ ghi bàn hậu nghiệm) "
            f"dựa trên {'xG & áp lực dứt điểm' if has_xg else 'số cú sút'} thực tế."
        )
        sig_en = (
            f"{home_team} are outperforming pre-match priors ({dh_pct:+.1f}% posterior scoring rate) "
            f"driven by {'live xG & shot pressure' if has_xg else 'the live shot counts'}."
        )
    elif da_pct > max(dh_pct, 0.0):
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
    Minute-by-minute momentum in [-100, +100]: the net 5-minute exponentially decayed xG (home - away), the same
    quantity the in-play model uses, shown as 100 * tanh(net / sd) with sd = its spread on the training minutes.
    Only real shots move it; minutes without shots decay toward 0.
    """
    _ = (events, live_stats, home_team_seed, minute_telemetry)  # kept for call-site compatibility
    end_min = max(1, int(round(current_minute)))
    scale = get_fitted_params().momentum_scales.xg_5m_decay
    net_by_minute = [0.0] * (end_min + 1)
    for sh in shots:
        if sh.minute > current_minute + 0.5:
            continue
        m = max(1, min(end_min, int(math.ceil(sh.minute))))
        net_by_minute[m] += sh.xg if sh.team == "home" else -sh.xg
    bars: list[MomentumBarPoint] = []
    carry = 0.0
    step = math.exp(-1.0 / MOMENTUM_CHART_DECAY_MIN)
    for m in range(1, end_min + 1):
        carry = carry * step + net_by_minute[m]
        bars.append(MomentumBarPoint(minute=m, pressure=round(100.0 * math.tanh(carry / scale), 1)))
    return bars

"""Single-Leg & 2-Leg Aggregate Knockout, Extra Time (30'), and 5-Taker Markov Penalty Shootout Engine."""

from __future__ import annotations

import numpy as np

from app.engine.calibration_loader import get_calibrated_params
from app.engine.markov_red_card import red_card_multiplier
from app.engine.penalty_shootout import compute_markov_penalty_shootout
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.schemas.analytics_schema import KnockoutQualificationResult
from app.schemas.match_schema import KnockoutConfig, PlayerProfile, TrajectoryQueryResult


def evaluate_knockout_qualification(
    query_result: TrajectoryQueryResult,
    lambda_home_pre: float,
    lambda_away_pre: float,
    knockout_config: KnockoutConfig,
    rho: float | None = None,
    roster: list[PlayerProfile] | None = None,
    shootout_takers_override: dict[str, list[str]] | None = None,
) -> KnockoutQualificationResult:
    """
    Compute exact To-Qualify probabilities across:
      1. Direct qualification within 90'+ regular time (including 1st-leg aggregate if 2-leg)
      2. Extra Time (30 minutes) modeled via Dixon-Coles Poisson with red-card & Bayesian carry-over
      3. Exact 5-Taker + GK Save% + Sudden-Death Markov Penalty Shootout when tied after Extra Time
    """
    cal = get_calibrated_params()
    et_factor = float(cal["extra_time_intensity_factor"])
    dc_rho = float(cal["dixon_coles_rho"]) if rho is None else float(rho)

    fl_h = knockout_config.first_leg_home_goals if knockout_config.is_two_leg else 0
    fl_a = knockout_config.first_leg_away_goals if knockout_config.is_two_leg else 0
    agg_h = query_result.state.home_goals + fl_h
    agg_a = query_result.state.away_goals + fl_a

    if not knockout_config.enabled:
        # Not a knockout tie: "qualify" just splits the draw evenly (no tie-break is played)
        return KnockoutQualificationResult(
            enabled=False,
            is_two_leg=knockout_config.is_two_leg,
            aggregate_home=agg_h,
            aggregate_away=agg_a,
            first_leg_home_goals=fl_h,
            first_leg_away_goals=fl_a,
            home_qualify_prob=query_result.probabilities.home_win + 0.5 * query_result.probabilities.draw,
            away_qualify_prob=query_result.probabilities.away_win + 0.5 * query_result.probabilities.draw,
        )

    mat = np.array(query_result.score_matrix_11x11, dtype=np.float64)
    rows, cols = np.indices(mat.shape)
    agg_diff = (rows + fl_h) - (cols + fl_a)

    home_90 = float(mat[agg_diff > 0].sum())
    tie_90 = float(mat[agg_diff == 0].sum())
    away_90 = float(mat[agg_diff < 0].sum())

    # A 120-minute trajectory (the match has gone to extra time) already covers ET in score_matrix_11x11, at every
    # minute; a 90-minute one, stoppage time included, ends at full time, so a tie still plays ET
    already_in_et = query_result.total_minutes >= 120
    if already_in_et:
        home_et = 0.0
        away_et = 0.0
        pens_prob = tie_90
    else:
        gamma_h, gamma_a = red_card_multiplier(
            home_reds=query_result.state.home_reds,
            away_reds=query_result.state.away_reds,
        )
        et_lam_h = lambda_home_pre * et_factor * gamma_h * query_result.bayesian_multiplier_home
        et_lam_a = lambda_away_pre * et_factor * gamma_a * query_result.bayesian_multiplier_away
        et_grid = remaining_goals_distribution(
            lambda_home_rem=et_lam_h,
            lambda_away_rem=et_lam_a,
            rho_effective=dc_rho * et_factor,
            max_delta_goals=12,
        )
        et_r, et_c = np.indices(et_grid.shape)
        p_home_win_et_cond = float(et_grid[et_r > et_c].sum())
        p_draw_et_cond = float(et_grid[et_r == et_c].sum())
        p_away_win_et_cond = float(et_grid[et_r < et_c].sum())

        home_et = tie_90 * p_home_win_et_cond
        away_et = tie_90 * p_away_win_et_cond
        pens_prob = tie_90 * p_draw_et_cond

    shootout_detail = compute_markov_penalty_shootout(
        roster=roster,
        fallback_home_skill=knockout_config.home_penalty_skill,
        shootout_takers_override=shootout_takers_override,
    )
    pen_home_skill = shootout_detail.home_shootout_win_prob
    home_pens = pens_prob * pen_home_skill
    away_pens = pens_prob * (1.0 - pen_home_skill)

    total_home = round(home_90 + home_et + home_pens, 6)
    total_away = round(max(0.0, 1.0 - total_home), 6)

    return KnockoutQualificationResult(
        enabled=True,
        is_two_leg=knockout_config.is_two_leg,
        aggregate_home=agg_h,
        aggregate_away=agg_a,
        first_leg_home_goals=fl_h,
        first_leg_away_goals=fl_a,
        home_qualify_prob=total_home,
        away_qualify_prob=total_away,
        extra_time_prob=round(0.0 if already_in_et else tie_90, 6),
        penalties_prob=round(pens_prob, 6),
        home_qualify_90=round(home_90, 6),
        away_qualify_90=round(away_90, 6),
        home_qualify_et=round(home_et, 6),
        away_qualify_et=round(away_et, 6),
        home_qualify_pens=round(home_pens, 6),
        away_qualify_pens=round(away_pens, 6),
        shootout_detail=shootout_detail,
    )

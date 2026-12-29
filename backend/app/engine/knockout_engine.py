"""Single-Leg & 2-Leg Aggregate Knockout, Extra Time (30'), and 5-Taker Markov Penalty Shootout Engine."""

from __future__ import annotations

import numpy as np

from app.engine import inplay_model
from app.engine.fitted_params import get_fitted_params
from app.engine.penalty_shootout import compute_markov_penalty_shootout
from app.schemas.analytics_schema import KnockoutQualificationResult
from app.schemas.match_schema import KnockoutConfig, PlayerProfile, TeamSide, TrajectoryQueryResult


def evaluate_knockout_qualification(
    query_result: TrajectoryQueryResult,
    lambda_home_pre: float,
    lambda_away_pre: float,
    knockout_config: KnockoutConfig,
    roster: list[PlayerProfile] | None = None,
    shootout_takers_override: dict[str, list[str]] | None = None,
    total_minutes: int = 90,
    shootout_winner: TeamSide | None = None,
) -> KnockoutQualificationResult:
    """
    Compute exact To-Qualify probabilities across:
      1. Direct qualification within 90'+ regular time (including 1st-leg aggregate if 2-leg)
      2. Extra Time (30 minutes) modeled via Dixon-Coles Poisson with red-card & Bayesian carry-over
      3. Exact 5-Taker + GK Save% + Sudden-Death Markov Penalty Shootout when tied after Extra Time
    `total_minutes`: the match length `query_result` was computed with (120 once extra time is being played).
    `shootout_winner`: the side that won the shoot-out, once it is over: a level tie is that side's, with no extra time
    left to play and no shoot-out left to forecast (`shootout_detail` None).
    """
    et_factor = get_fitted_params().extra_time_intensity_factor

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

    # A 120-minute match length (the match has gone to extra time) means score_matrix_11x11 already covers ET, at
    # every minute; a 90-minute one, stoppage time included, ends at full time, so a tie still plays ET
    already_in_et = total_minutes >= 120 or shootout_winner is not None
    if already_in_et:
        home_et = 0.0
        away_et = 0.0
        pens_prob = tie_90
    else:
        et_mat = inplay_model.extra_time_matrix(
            inplay_model.fitted(),
            lambda_home_pre,
            lambda_away_pre,
            et_factor,
            query_result.state.home_reds,
            query_result.state.away_reds,
            query_result.bayesian_multiplier_home,
            query_result.bayesian_multiplier_away,
        )
        p_home_win_et_cond, p_draw_et_cond, p_away_win_et_cond = (float(v) for v in inplay_model.outcome_probs(et_mat))

        home_et = tie_90 * p_home_win_et_cond
        away_et = tie_90 * p_away_win_et_cond
        pens_prob = tie_90 * p_draw_et_cond

    if shootout_winner is not None:
        shootout_detail = None
        pen_home_skill = 1.0 if shootout_winner == "home" else 0.0
    else:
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

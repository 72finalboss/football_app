"""Quantitative football probability, tactical coaching, and broadcast analytics engines."""

from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    compute_bayesian_lambda_multipliers,
    summarize_bayesian_adjustment,
)
from app.engine.broadcast_caster import build_caster_desk, compute_next_goal_swing
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.markov_red_card import (
    ctmc_red_card_transition_matrix,
    game_state_multiplier,
    phi_time,
    red_card_multiplier,
)
from app.engine.momentum import build_ghost_ribbon, build_ribbon_and_markers
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.engine.strength_model import compute_lambdas_from_team_ratings
from app.engine.tactical_coach import (
    compute_goal_timing_threat,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard

__all__ = [
    "TrajectoryEngine",
    "aggregate_match_probabilities",
    "build_attack_momentum_wave",
    "build_caster_desk",
    "build_ghost_ribbon",
    "build_ribbon_and_markers",
    "build_score_matrix_11x11",
    "compute_bayesian_lambda_multipliers",
    "compute_goal_timing_threat",
    "compute_lambdas_from_team_ratings",
    "compute_next_goal_swing",
    "compute_player_wpa_leaderboard",
    "compute_zone_and_finishing_diagnostics",
    "ctmc_red_card_transition_matrix",
    "evaluate_coach_decision_lab",
    "evaluate_knockout_qualification",
    "extract_top_exact_scores",
    "game_state_multiplier",
    "phi_time",
    "red_card_multiplier",
    "remaining_goals_distribution",
    "summarize_bayesian_adjustment",
]

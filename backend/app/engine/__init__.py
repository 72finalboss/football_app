"""Quantitative Core Engine v2 exports."""

from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    compute_bayesian_lambda_multipliers,
    summarize_bayesian_adjustment,
)
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.markets_engine import (
    build_match_markets,
    compute_asian_handicap_line,
    compute_ev_and_kelly,
    compute_goal_timing_outlook,
)
from app.engine.markov_red_card import (
    ctmc_red_card_transition_matrix,
    game_state_multiplier,
    phi_time,
    phi_time_interval,
    red_card_multiplier,
)
from app.engine.momentum import build_ghost_ribbon, build_ribbon_and_markers
from app.engine.odds_solver import solve_lambdas_from_1x2_odds
from app.engine.poisson_dixon_coles import (
    dixon_coles_tau_matrix,
    poisson_pmf_vector,
    remaining_goals_distribution,
)
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard

__all__ = [
    "TrajectoryEngine",
    "aggregate_match_probabilities",
    "build_attack_momentum_wave",
    "build_ghost_ribbon",
    "build_match_markets",
    "build_ribbon_and_markers",
    "build_score_matrix_11x11",
    "compute_asian_handicap_line",
    "compute_bayesian_lambda_multipliers",
    "compute_ev_and_kelly",
    "compute_goal_timing_outlook",
    "compute_player_wpa_leaderboard",
    "ctmc_red_card_transition_matrix",
    "dixon_coles_tau_matrix",
    "evaluate_knockout_qualification",
    "extract_top_exact_scores",
    "game_state_multiplier",
    "phi_time",
    "phi_time_interval",
    "poisson_pmf_vector",
    "red_card_multiplier",
    "remaining_goals_distribution",
    "solve_lambdas_from_1x2_odds",
    "summarize_bayesian_adjustment",
]

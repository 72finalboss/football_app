"""Quantitative Core Engine exports."""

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

__all__ = [
    "TrajectoryEngine",
    "aggregate_match_probabilities",
    "build_ghost_ribbon",
    "build_ribbon_and_markers",
    "build_score_matrix_11x11",
    "ctmc_red_card_transition_matrix",
    "dixon_coles_tau_matrix",
    "extract_top_exact_scores",
    "game_state_multiplier",
    "phi_time",
    "phi_time_interval",
    "poisson_pmf_vector",
    "red_card_multiplier",
    "remaining_goals_distribution",
    "solve_lambdas_from_1x2_odds",
]

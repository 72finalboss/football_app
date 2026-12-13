"""11x11 Exact Score Matrix (0..10 x 0..10), 6x6 Folded Grid (0..5+), and Scoreline Prediction Summary."""

from __future__ import annotations

import numpy as np

from app.schemas.match_schema import (
    ExactScoreProbability,
    MatchProbabilities,
    RemainingXG,
    ScorelinePredictionSummary,
)

MATRIX_DIM: int = 11  # Exact scores 0..10 x 0..10 (121 cells)
MAX_SCORE_INDEX: int = MATRIX_DIM - 1  # 10 represents 10+
COMPACT_GRID_DIM: int = 6  # Folded 0, 1, 2, 3, 4, 5+


def build_folded_score_grid_6x6(matrix_11x11: np.ndarray) -> list[list[float]]:
    """
    Fold the 11x11 final score distribution into a compact 6x6 (0, 1, 2, 3, 4, 5+) probability grid.

    Index 5 aggregates all final goal counts >= 5 so the 6x6 grid sums strictly to 1.0.
    """
    grid = np.zeros((COMPACT_GRID_DIM, COMPACT_GRID_DIM), dtype=np.float64)
    idx_map = np.minimum(COMPACT_GRID_DIM - 1, np.arange(MATRIX_DIM, dtype=np.int64))
    i_m, j_m = np.meshgrid(idx_map, idx_map, indexing="ij")
    np.add.at(grid, (i_m, j_m), matrix_11x11)
    tot = float(grid.sum())
    if tot > 0.0:
        grid /= tot
    return [[round(float(val), 6) for val in row] for row in grid]


def aggregate_match_probabilities(matrix_11x11: np.ndarray) -> MatchProbabilities:
    """
    Derive Home Win, Draw, and Away Win probabilities directly from the 11x11 score matrix:
    - Home Win (P_H): Strict lower triangle (i > j)
    - Draw (P_D): Main diagonal (i == j)
    - Away Win (P_A): Strict upper triangle (i < j)
    """
    p_home = float(np.tril(matrix_11x11, k=-1).sum())
    p_draw = float(np.trace(matrix_11x11))
    p_away = float(np.triu(matrix_11x11, k=1).sum())

    total = p_home + p_draw + p_away
    if total > 0.0 and abs(total - 1.0) > 1e-12:
        p_home /= total
        p_draw /= total
        p_away /= total

    return MatchProbabilities(
        home_win=round(p_home, 6),
        draw=round(p_draw, 6),
        away_win=round(max(0.0, 1.0 - round(p_home, 6) - round(p_draw, 6)), 6),
    )


def extract_top_exact_scores(
    matrix_11x11: np.ndarray,
    top_k: int = 5,
) -> list[ExactScoreProbability]:
    """Return the top-K most probable exact final scorelines sorted descending by probability."""
    flat_indices = np.argsort(matrix_11x11, axis=None)[::-1]
    results: list[ExactScoreProbability] = []
    for flat_idx in flat_indices[:top_k]:
        i, j = divmod(int(flat_idx), MATRIX_DIM)
        prob = float(matrix_11x11[i, j])
        if prob <= 0.0 and results:
            break
        h_label = "10+" if i == MAX_SCORE_INDEX else str(i)
        a_label = "10+" if j == MAX_SCORE_INDEX else str(j)
        results.append(
            ExactScoreProbability(
                score=f"{h_label}-{a_label}",
                home_goals=i,
                away_goals=j,
                probability=round(prob, 6),
            )
        )
    return results


def build_scoreline_prediction_summary(
    matrix_11x11: np.ndarray,
    home_goals: int,
    away_goals: int,
    lam_home_rem: float,
    lam_away_rem: float,
    elapsed_xg_home: float,
    elapsed_xg_away: float,
) -> ScorelinePredictionSummary:
    """Build explicit Exact Scoreline Prediction summary (#1 score, Top 5, Projected Goals/xG & 0-5+ Grid)."""
    top_5 = extract_top_exact_scores(matrix_11x11, top_k=5)
    most_likely = (
        top_5[0]
        if top_5
        else ExactScoreProbability(
            score=f"{home_goals}-{away_goals}",
            home_goals=min(MAX_SCORE_INDEX, home_goals),
            away_goals=min(MAX_SCORE_INDEX, away_goals),
            probability=1.0,
        )
    )
    proj_goals = RemainingXG(
        home=round(max(0.0, home_goals + lam_home_rem), 2),
        away=round(max(0.0, away_goals + lam_away_rem), 2),
    )
    proj_xg = RemainingXG(
        home=round(max(0.0, elapsed_xg_home + lam_home_rem), 2),
        away=round(max(0.0, elapsed_xg_away + lam_away_rem), 2),
    )
    folded_6x6 = build_folded_score_grid_6x6(matrix_11x11)
    return ScorelinePredictionSummary(
        most_likely_score=most_likely,
        top_5_scores=top_5,
        projected_final_goals=proj_goals,
        projected_final_xg=proj_xg,
        score_grid_6x6=folded_6x6,
    )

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


def build_score_matrix_11x11(
    delta_grid: np.ndarray,
    home_goals: int,
    away_goals: int,
) -> np.ndarray:
    """
    Shift remaining-goals distribution by current score (g_H, g_A) into the 11x11 final score grid.

    Guarantees:
    1. Feasibility Mask: M[i, j] == 0.0 for all i < min(10, g_H) or j < min(10, g_A).
    2. Tail Capping: All probability mass for final goals >= 10 is folded into index 10.
    3. Exact Normalization: sum_{i=0..10, j=0..10} M[i, j] == 1.0.
    """
    g_h = max(0, int(home_goals))
    g_a = max(0, int(away_goals))

    matrix = np.zeros((MATRIX_DIM, MATRIX_DIM), dtype=np.float64)

    n_rows, n_cols = delta_grid.shape
    final_i = np.minimum(MAX_SCORE_INDEX, g_h + np.arange(n_rows, dtype=np.int64))
    final_j = np.minimum(MAX_SCORE_INDEX, g_a + np.arange(n_cols, dtype=np.int64))

    i_mesh, j_mesh = np.meshgrid(final_i, final_j, indexing="ij")
    np.add.at(matrix, (i_mesh, j_mesh), delta_grid)

    # Enforce strict zero on impossible scorelines below current goals (when g_H, g_A <= 10)
    if g_h > 0:
        matrix[: min(g_h, MATRIX_DIM), :] = 0.0
    if g_a > 0:
        matrix[:, : min(g_a, MATRIX_DIM)] = 0.0

    total = float(matrix.sum())
    if total > 0.0:
        matrix /= total
    else:
        clamped_h = min(MAX_SCORE_INDEX, g_h)
        clamped_a = min(MAX_SCORE_INDEX, g_a)
        matrix[clamped_h, clamped_a] = 1.0

    return matrix


def get_time_bucket_temperature(minute: float, total_minutes: int = 90) -> float:
    """
    Smoothly interpolated time-bucketed temperature T(t) across 0'-30', 30'-60', 60'-90'+
    fitted via 5-fold GroupKFold(match_id) in `calibrated_params.json`.
    """
    from app.engine.calibration_loader import get_calibrated_params

    tb = get_calibrated_params().get("time_bucket_temperatures") or {}
    t0 = float(tb.get("t_0_30", 1.0))
    t1 = float(tb.get("t_30_60", 1.0))
    t2 = float(tb.get("t_60_90p", 1.0))

    scale = max(1.0, float(total_minutes)) / 90.0
    m = float(minute) / scale
    if m <= 15.0:
        temp = t0
    elif m <= 45.0:
        temp = t0 + ((m - 15.0) / 30.0) * (t1 - t0)
    elif m <= 75.0:
        temp = t1 + ((m - 45.0) / 30.0) * (t2 - t1)
    else:
        temp = t2
    return max(0.75, min(1.35, temp))


def apply_temperature_scaling_11x11(
    matrix_11x11: np.ndarray,
    temperature: float,
) -> np.ndarray:
    """
    Apply scalar temperature scaling P'[i,j] proportional to P[i,j]^(1/T) on feasible cells only.
    Preserves strict zero on impossible scorelines, exact normalization, score ordering, and
    100% consistency between the 11x11 score matrix and Win/Draw/Loss probabilities.
    """
    if abs(temperature - 1.0) < 1e-4:
        return matrix_11x11
    mask = matrix_11x11 > 0.0
    if int(mask.sum()) <= 1:
        return matrix_11x11
    scaled = np.zeros_like(matrix_11x11)
    scaled[mask] = np.power(matrix_11x11[mask], 1.0 / temperature)
    total = float(scaled.sum())
    if total > 0.0:
        scaled /= total
        return scaled
    return matrix_11x11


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
        home=round(max(0.0, float(home_goals) + float(lam_home_rem)), 2),
        away=round(max(0.0, float(away_goals) + float(lam_away_rem)), 2),
    )
    proj_xg = RemainingXG(
        home=round(max(0.0, float(elapsed_xg_home) + float(lam_home_rem)), 2),
        away=round(max(0.0, float(elapsed_xg_away) + float(lam_away_rem)), 2),
    )
    folded_6x6 = build_folded_score_grid_6x6(matrix_11x11)
    return ScorelinePredictionSummary(
        most_likely_score=most_likely,
        top_5_scores=top_5,
        projected_final_goals=proj_goals,
        projected_final_xg=proj_xg,
        score_grid_6x6=folded_6x6,
    )

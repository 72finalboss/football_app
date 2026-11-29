"""Unit tests for 11x11 Exact Score Matrix invariants, feasibility mask, and tail folding."""

import numpy as np
import pytest

from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.engine.trajectory import TrajectoryEngine


@pytest.mark.parametrize(
    "minute,home_goals,away_goals,home_reds,away_reds,added_time",
    [
        (0.0, 0, 0, 0, 0, 0),
        (25.0, 1, 0, 0, 0, 3),
        (45.0, 0, 2, 1, 0, 2),
        (65.0, 1, 1, 0, 1, 4),
        (88.0, 3, 2, 1, 1, 5),
        (90.0, 2, 1, 0, 0, 0),
        (94.0, 2, 2, 0, 0, 4),
        (75.0, 8, 1, 0, 2, 3),
    ],
)
def test_score_matrix_11x11_dimensions_and_normalization(
    minute: float,
    home_goals: int,
    away_goals: int,
    home_reds: int,
    away_reds: int,
    added_time: int,
) -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.65, lambda_away_pre=1.25)
    res = tr.query(
        minute=minute,
        home_goals=home_goals,
        away_goals=away_goals,
        home_reds=home_reds,
        away_reds=away_reds,
        added_time=added_time,
    )

    mat = np.array(res.score_matrix_11x11, dtype=np.float64)
    assert mat.shape == (11, 11)
    assert np.all(mat >= 0.0)
    assert mat.sum() == pytest.approx(1.0, abs=1e-4)

    # Feasibility mask: all cells below current goals must be strictly 0.0
    for i in range(min(11, home_goals)):
        assert np.all(mat[i, :] == 0.0)
    for j in range(min(11, away_goals)):
        assert np.all(mat[:, j] == 0.0)

    # Outcome sum consistency
    prob_sum = (
        res.probabilities.home_win
        + res.probabilities.draw
        + res.probabilities.away_win
    )
    assert prob_sum == pytest.approx(1.0, abs=1e-5)

    # Verify triangle sums match probabilities
    assert np.tril(mat, k=-1).sum() == pytest.approx(res.probabilities.home_win, abs=1e-4)
    assert np.trace(mat) == pytest.approx(res.probabilities.draw, abs=1e-4)
    assert np.triu(mat, k=1).sum() == pytest.approx(res.probabilities.away_win, abs=1e-4)


def test_tail_capping_at_boundary_10() -> None:
    # Extreme high-scoring state (9-8 with substantial remaining xG) folds >=10 into index 10
    delta_grid = remaining_goals_distribution(2.5, 2.0, rho_effective=-0.05)
    mat = build_score_matrix_11x11(delta_grid, home_goals=9, away_goals=8)
    assert mat.shape == (11, 11)
    assert mat.sum() == pytest.approx(1.0, abs=1e-9)
    assert mat[10, 10] > 0.05
    probs = aggregate_match_probabilities(mat)
    assert (probs.home_win + probs.draw + probs.away_win) == pytest.approx(1.0, abs=1e-6)

    top_scores = extract_top_exact_scores(mat, top_k=3)
    assert len(top_scores) == 3
    assert top_scores[0].probability >= top_scores[1].probability >= top_scores[2].probability


def test_full_time_collapses_to_exact_current_score() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    res = tr.query(minute=94.0, home_goals=2, away_goals=1, added_time=4)
    assert res.phi_time == 0.0
    assert res.score_matrix_11x11[2][1] == pytest.approx(1.0, abs=1e-6)
    assert res.probabilities.home_win == pytest.approx(1.0, abs=1e-6)
    assert res.probabilities.draw == pytest.approx(0.0, abs=1e-6)
    assert res.probabilities.away_win == pytest.approx(0.0, abs=1e-6)

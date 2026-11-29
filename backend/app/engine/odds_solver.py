"""Inverse SciPy solver converting decimal 1X2 bookmaker odds into pre-match (lambda_H, lambda_A)."""

from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares

from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import build_score_matrix_11x11
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchProbabilities, OddsConvertResponse


def solve_lambdas_from_1x2_odds(
    odds_home: float,
    odds_draw: float,
    odds_away: float,
    rho: float = -0.10,
) -> OddsConvertResponse:
    """
    Remove bookmaker margin (overround) from decimal 1X2 odds and solve for
    pre-match expected goals (lambda_home_pre, lambda_away_pre) using nonlinear least squares
    against the exact unrounded Dixon-Coles 11x11 score matrix at minute 0.
    """
    inv_h = 1.0 / max(1.01, float(odds_home))
    inv_d = 1.0 / max(1.01, float(odds_draw))
    inv_a = 1.0 / max(1.01, float(odds_away))
    raw_sum = inv_h + inv_d + inv_a
    overround_pct = round((raw_sum - 1.0) * 100.0, 2)

    p_h_fair = inv_h / raw_sum
    p_d_fair = inv_d / raw_sum
    p_a_fair = inv_a / raw_sum

    def residuals(params: np.ndarray) -> np.ndarray:
        lam_h, lam_a = float(params[0]), float(params[1])
        delta_grid = remaining_goals_distribution(lam_h, lam_a, rho_effective=rho)
        mat = build_score_matrix_11x11(delta_grid, home_goals=0, away_goals=0)
        p_h = float(np.tril(mat, k=-1).sum())
        p_d = float(np.trace(mat))
        p_a = float(np.triu(mat, k=1).sum())
        return np.array(
            [p_h - p_h_fair, p_d - p_d_fair, p_a - p_a_fair],
            dtype=np.float64,
        )

    total_goals_guess = max(1.4, min(4.2, 2.75 * (0.27 / max(0.10, p_d_fair)) ** 0.65))
    share_h = p_h_fair + 0.5 * p_d_fair
    x0 = np.array(
        [
            max(0.25, total_goals_guess * share_h),
            max(0.25, total_goals_guess * (1.0 - share_h)),
        ],
        dtype=np.float64,
    )

    sol = least_squares(
        residuals,
        x0=x0,
        bounds=([0.10, 0.10], [5.50, 5.50]),
        diff_step=1e-5,
        ftol=1e-10,
        xtol=1e-10,
        max_nfev=150,
    )
    lam_h_opt = round(float(sol.x[0]), 4)
    lam_a_opt = round(float(sol.x[1]), 4)

    fitted_eng = TrajectoryEngine(lambda_home_pre=lam_h_opt, lambda_away_pre=lam_a_opt, rho=rho)
    fitted_q = fitted_eng.query(0.0, 0, 0, 0, 0)

    return OddsConvertResponse(
        lambda_home_pre=lam_h_opt,
        lambda_away_pre=lam_a_opt,
        fair_probabilities=MatchProbabilities(
            home_win=round(p_h_fair, 6),
            draw=round(p_d_fair, 6),
            away_win=round(max(0.0, 1.0 - round(p_h_fair, 6) - round(p_d_fair, 6)), 6),
        ),
        fitted_probabilities=fitted_q.probabilities,
        overround_pct=overround_pct,
    )

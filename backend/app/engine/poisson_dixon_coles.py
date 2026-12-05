"""Vectorized Bivariate Poisson PMF with Dixon-Coles low-score correlation adjustment."""

from __future__ import annotations

import numpy as np
from scipy.special import gammaln

_MAX_PRECOMPUTED_GOALS = 32
_KS = np.arange(_MAX_PRECOMPUTED_GOALS, dtype=np.float64)
_LOG_FACTORIALS = gammaln(_KS + 1.0)


def poisson_pmf_vector(lam: float, max_goals: int = 22) -> np.ndarray:
    """Fast vectorized Poisson PMF P(X = k) for k = 0..max_goals."""
    size = max_goals + 1
    if lam <= 1e-12:
        out = np.zeros(size, dtype=np.float64)
        out[0] = 1.0
        return out

    ks = _KS[:size]
    log_fact = _LOG_FACTORIALS[:size]
    log_pmf = -lam + ks * np.log(lam) - log_fact
    return np.exp(log_pmf)


def dixon_coles_tau_matrix(
    lambda_home: float,
    lambda_away: float,
    rho: float,
    size: int,
) -> np.ndarray:
    """
    Build the Dixon-Coles low-score correlation matrix tau_rho(delta_i, delta_j).

    Adjusts (0,0), (0,1), (1,0), and (1,1) to capture empirical draw / tight-game correlation:
      tau(0, 0) = 1 - lambda_H * lambda_A * rho
      tau(0, 1) = 1 + lambda_H * rho
      tau(1, 0) = 1 + lambda_A * rho
      tau(1, 1) = 1 - rho
      otherwise = 1.0
    """
    tau = np.ones((size, size), dtype=np.float64)
    if abs(rho) <= 1e-12 or (lambda_home <= 1e-12 and lambda_away <= 1e-12):
        return tau

    tau[0, 0] = max(0.0, 1.0 - lambda_home * lambda_away * rho)
    if size > 1:
        tau[0, 1] = max(0.0, 1.0 + lambda_home * rho)
        tau[1, 0] = max(0.0, 1.0 + lambda_away * rho)
        tau[1, 1] = max(0.0, 1.0 - rho)
    return tau


def remaining_goals_distribution(
    lambda_home_rem: float,
    lambda_away_rem: float,
    rho_effective: float = -0.10,
    max_delta_goals: int = 22,
) -> np.ndarray:
    """
    Compute joint probability grid P(Delta G_H = di, Delta G_A = dj) for di, dj in 0..max_delta_goals.
    """
    lam_h = max(0.0, float(lambda_home_rem))
    lam_a = max(0.0, float(lambda_away_rem))

    pmf_h = poisson_pmf_vector(lam_h, max_goals=max_delta_goals)
    pmf_a = poisson_pmf_vector(lam_a, max_goals=max_delta_goals)
    joint = np.outer(pmf_h, pmf_a)

    if lam_h > 1e-12 or lam_a > 1e-12:
        tau = dixon_coles_tau_matrix(lam_h, lam_a, rho_effective, size=max_delta_goals + 1)
        joint *= tau

    total = float(joint.sum())
    if total > 0.0:
        joint /= total
    else:
        joint[0, 0] = 1.0

    return joint

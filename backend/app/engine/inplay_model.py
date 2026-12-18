"""The in-play model, written once: the fit (`scripts/fit_and_backtest.py`), its holdout evaluation and the live engine
all call it, so what is served is exactly what was fitted. (The offline frontend engine mirrors it;
`scripts/sync_offline_engine.py` copies the fitted numbers and the golden fixtures its parity test replays.)

Remaining-goal rate for a side = pre-match rate x phi x red-card factor x game-state factor x live factor, where phi is
the share of a match's goal intensity still to come (the fitted 5-minute goal-time curve plus 90'+ stoppage weight).
The final score is Dixon-Coles on the remaining goals (rho scaled by phi), shifted by the current score into an 11x11
grid (10+ folded into 10), then temperature-scaled for the minute (P' ~ P^(1/T)).

Live factor (Gamma-Poisson conjugate update of the full-match rate):
    rate_post = (lambda_pre + kappa * xG * m) / (1 + kappa * elapsed_share)
with m = exp(possession_coef * possession_edge + momentum_tilt). At kick-off (elapsed 0, xG 0) it equals the
pre-match rate exactly; kappa (data weight) is fitted, as are the possession and momentum coefficients. Momentum
inputs (defined by `match_timeline.py`, which computes them) are standardised by their spread on the training minutes
(tanh(diff / sd)). Every effect is exponential, so
rates stay positive without clipping.

Game-state factor: exp(effect) for the leading / trailing side, by goal difference (1 or 2+). The one-goal effects
change linearly over the last 25 minutes of regulation ("late" share 0 -> 1 from 65' to 90'); that knot is a
structural choice of this model (like choosing a basis), not a fitted number.

Entry points: `rates` / `batch` (vectorised over rows, used by the fit), `query` (one state, used by
`TrajectoryEngine`), `scenario_matrix` (the score grid for rates someone else modified: Coach Lab substitutions, season
records), `extra_time_matrix` (knockout extra time), `expected_goals_between` (an interval, for hold-the-score
survival) and `kickoff_outcome_probs` (the pre-match prior fits' likelihood, before temperature scaling exists).
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.special import gammaln

from app.engine.fitted_params import FittedParams, get_fitted_params

MOMENTUM_FEATURES: tuple[str, ...] = ("shots_10m", "xg_5m_decay", "xg_15m_decay", "box_shots_15m", "field_tilt_15m")
LATE_START_MINUTE = 65.0
LATE_SPAN_MINUTES = 25.0

MATRIX_DIM = 11  # final scores 0..10 per side, 10 = 10+
MAX_REMAINING_GOALS = 22  # remaining goals per side on the Dixon-Coles grid before folding into MATRIX_DIM
_KS = np.arange(MAX_REMAINING_GOALS + 1, dtype=np.float64)
_LOG_FACT = gammaln(_KS + 1.0)
_PMF_OF_ZERO_RATE = (_KS == 0).astype(np.float64)  # all mass on 0 goals
# _FOLD_BY_GOALS[g]: (11, 23) 0/1 map from k remaining goals to final score min(10, g + k), for current goals g = 0..10
# (more than 10 folds like 10)
_FOLD_BY_GOALS = (
    np.minimum(MATRIX_DIM - 1, np.arange(MATRIX_DIM)[:, None, None] + np.arange(MAX_REMAINING_GOALS + 1)[None, None, :])
    == np.arange(MATRIX_DIM)[None, :, None]
).astype(np.float64)
_TEMPERATURE_KNOTS = (15.0, 45.0, 75.0)  # 0'-30' / 30'-60' / 60'-90'+ bucket mid-points (stretched for 120 minutes)
for _table in (_KS, _LOG_FACT, _PMF_OF_ZERO_RATE, _FOLD_BY_GOALS):
    _table.setflags(write=False)
# Final score of k goals from 0-0 (10+ folded into 10) and the outcome each (home k, away k) cell of the remaining-goals
# grid lands in: (3, 23, 23) masks for home win / draw / away win.
_KICKOFF_FINAL = np.minimum(MATRIX_DIM - 1, np.arange(MAX_REMAINING_GOALS + 1))
_KICKOFF_OUTCOME_MASKS = np.stack(
    [
        _KICKOFF_FINAL[:, None] > _KICKOFF_FINAL[None, :],
        _KICKOFF_FINAL[:, None] == _KICKOFF_FINAL[None, :],
        _KICKOFF_FINAL[:, None] < _KICKOFF_FINAL[None, :],
    ]
).astype(np.float64)


@dataclass(frozen=True)
class InPlayParams:
    """Every fitted number the in-play model reads. `from_fitted` is the served set; the fit builds one from the
    values it is fitting."""

    rho: float
    kappa: float
    possession_coef: float
    momentum_weights: tuple[float, ...]  # MOMENTUM_FEATURES order
    momentum_scales: tuple[float, ...]
    game_state: tuple[float, ...]  # lead1_early, lead1_counter_late, trail1_base, trail1_late, lead2plus, trail2plus
    beta_self: float
    beta_opp: float
    shares_5m: tuple[float, ...]  # 18 regular-time 5-minute goal shares (45'+ folded into 40'-45')
    stoppage_2h_weight_per_min: float
    temperatures: tuple[float, float, float]  # 0'-30', 30'-60', 60'-90'+

    @classmethod
    def from_fitted(cls, fp: FittedParams) -> InPlayParams:
        mw, ms, gs, tb = fp.momentum_weights, fp.momentum_scales, fp.game_state_params, fp.time_bucket_temperatures
        return cls(
            rho=fp.dixon_coles_rho,
            kappa=fp.bayesian_prior_kappa,
            possession_coef=fp.possession_pace_coef,
            momentum_weights=(
                mw.w_shots_10m, mw.w_xg_5m_decay, mw.w_xg_15m_decay, mw.w_box_shots_15m, mw.w_field_tilt_15m
            ),
            momentum_scales=(ms.shots_10m, ms.xg_5m_decay, ms.xg_15m_decay, ms.box_shots_15m, ms.field_tilt_15m),
            game_state=(
                gs.lead1_early, gs.lead1_counter_late, gs.trail1_base, gs.trail1_late, gs.lead2plus, gs.trail2plus
            ),
            beta_self=fp.red_card_beta_self,
            beta_opp=fp.red_card_beta_opp,
            shares_5m=tuple(fp.time_intensity_5min_shares),
            stoppage_2h_weight_per_min=fp.stoppage_2h_weight_per_min,
            temperatures=(tb.t_0_30, tb.t_30_60, tb.t_60_90p),
        )


def fitted() -> InPlayParams:
    """The served parameters (from the committed `calibrated_params.json`)."""
    return InPlayParams.from_fitted(get_fitted_params())


@dataclass(frozen=True)
class LiveEvidence:
    """What has been seen so far, broadcast over rows: each side's xG, the home possession %, and the 5 momentum
    differences (home - away, MOMENTUM_FEATURES order, field tilt as home share - 0.5) on the last axis of
    `momentum_diffs`. Rows where `present` is False get no live update."""

    xg_home: Any
    xg_away: Any
    possession_home: Any
    momentum_diffs: Any
    present: Any = True


@dataclass(frozen=True)
class Rates:
    """Remaining expected goals per side and the live factors in them (arrays when the inputs are)."""

    phi: Any  # share of the match's goal intensity still to come
    home: Any
    away: Any
    live_home: Any
    live_away: Any


@functools.lru_cache(maxsize=64)
def _share_curve(shares_5m: tuple[float, ...], scale: float) -> tuple[np.ndarray, np.ndarray]:
    """Regular time's 5-minute band edges (minutes) and the share of intensity still to come at each edge: the
    remaining share is linear inside a band, so it is `np.interp` over these (read-only; cached per curve)."""
    shares = np.asarray(shares_5m, dtype=np.float64)
    norm = shares / (float(shares.sum()) or 1.0)
    edges = np.arange(len(shares) + 1, dtype=np.float64) * 5.0 * scale
    to_come = np.append(np.cumsum(norm[::-1])[::-1], 0.0)
    for a in (edges, to_come):
        a.setflags(write=False)
    return edges, to_come


def remaining_share(
    minute: Any, total_minutes: int = 90, added_time: Any = 0, params: InPlayParams | None = None
) -> Any:
    """phi(t): share of the match's goal intensity still to come after `minute`: 1 at kick-off, 0 at the final
    whistle, strictly decreasing in between. Regular time follows the fitted 5-minute curve (stretched for a
    120-minute match), stoppage time `stoppage_2h_weight_per_min` per added minute."""
    p = params or fitted()
    t = np.asarray(minute, dtype=np.float64)
    reg_end = float(max(1, total_minutes))
    extra = np.maximum(0.0, np.asarray(added_time, dtype=np.float64))
    full_end = reg_end + extra
    scale = reg_end / 90.0
    remaining = np.interp(t, *_share_curve(p.shares_5m, scale))
    stop = p.stoppage_2h_weight_per_min
    remaining = remaining + np.where(
        (extra > 0.0) & (t < full_end), stop * ((full_end - np.maximum(t, reg_end)) / scale), 0.0
    )
    phi = np.clip(remaining / (1.0 + stop * (extra / scale)), 0.0, 1.0)
    phi = np.where(t >= full_end, 0.0, np.where(t <= 0.0, 1.0, phi))
    return float(phi) if phi.ndim == 0 else phi


def temperature_at(minute: Any, total_minutes: int = 90, params: InPlayParams | None = None) -> Any:
    """Temperature T(t): the fitted 0'-30' / 30'-60' / 60'-90'+ values, linearly interpolated between the bucket
    mid-points (15', 45', 75'; stretched for a 120-minute match)."""
    m = np.asarray(minute, dtype=np.float64) / (max(1.0, total_minutes) / 90.0)
    temp = np.interp(m, _TEMPERATURE_KNOTS, (params or fitted()).temperatures)
    return float(temp) if np.ndim(temp) == 0 else temp


def _late_share(minute: Any) -> Any:
    return np.clip((np.asarray(minute, dtype=np.float64) - LATE_START_MINUTE) / LATE_SPAN_MINUTES, 0.0, 1.0)


def _momentum_tilt(diffs: Any, weights: Sequence[float], scales: Sequence[float]) -> Any:
    """sum_i w_i * tanh(diff_i / sd_i) over the last axis of `diffs`."""
    d = np.asarray(diffs, dtype=np.float64)
    return np.sum(np.asarray(weights, dtype=np.float64) * np.tanh(d / np.asarray(scales, dtype=np.float64)), axis=-1)


def _live_factors(p: InPlayParams, lam_pre_home: Any, lam_pre_away: Any, elapsed: Any, live: LiveEvidence) -> tuple[Any, Any]:
    """Posterior / prior ratio of each side's full-match rate after the evidence (1 where it is absent)."""
    log_m = p.possession_coef * (np.asarray(live.possession_home, dtype=np.float64) - 50.0) / 100.0 + _momentum_tilt(
        live.momentum_diffs, p.momentum_weights, p.momentum_scales
    )
    elapsed = np.asarray(elapsed, dtype=np.float64)

    def _factor(lam_pre: Any, xg: Any, log_mult: Any) -> Any:
        lam = np.maximum(1e-6, np.asarray(lam_pre, dtype=np.float64))
        post = (lam + p.kappa * np.asarray(xg, dtype=np.float64) * np.exp(log_mult)) / (1.0 + p.kappa * elapsed)
        return np.where(live.present, post / lam, 1.0)

    return _factor(lam_pre_home, live.xg_home, log_m), _factor(lam_pre_away, live.xg_away, -log_m)


def _red_card_factors(p: InPlayParams, home_reds: Any, away_reds: Any) -> tuple[Any, Any]:
    r_h = np.maximum(0, np.asarray(home_reds))
    r_a = np.maximum(0, np.asarray(away_reds))
    return np.exp(-p.beta_self * r_h + p.beta_opp * r_a), np.exp(-p.beta_self * r_a + p.beta_opp * r_h)


def _game_state_factors(p: InPlayParams, goal_diff: Any, minute: Any) -> tuple[Any, Any]:
    """(home factor, away factor) for the goal difference (home - away)."""
    gs = p.game_state
    lr = _late_share(minute)
    # each side's factor by the goal difference from its own view: <= -2, -1, 0, +1, >= +2
    by_diff = (np.exp(gs[5]), np.exp(gs[2] + gs[3] * lr), 1.0, np.exp(gs[0] * (1.0 - lr) + gs[1] * lr), np.exp(gs[4]))
    idx = (np.clip(np.asarray(goal_diff), -2, 2) + 2).astype(np.intp)
    return np.choose(idx, by_diff), np.choose(4 - idx, by_diff)


def _poisson_pmf(lam: np.ndarray) -> np.ndarray:
    """(rows, 23) Poisson pmf over 0..MAX_REMAINING_GOALS; all mass on 0 for a rate of (about) 0."""
    lam = np.asarray(lam, dtype=np.float64)[:, None]
    safe = np.maximum(lam, 1e-300)
    pmf = np.exp(-lam + _KS * np.log(safe) - _LOG_FACT)
    return np.where(lam <= 1e-12, _PMF_OF_ZERO_RATE, pmf)


def _remaining_goal_grids(lam_home: np.ndarray, lam_away: np.ndarray, rho_eff: np.ndarray) -> np.ndarray:
    """(rows, 23, 23) Dixon-Coles joint distribution of the goals still to come, normalised."""
    lh = np.maximum(0.0, lam_home)
    la = np.maximum(0.0, lam_away)
    n = lh.shape[0]
    pmf = _poisson_pmf(np.concatenate([lh, la]))  # both sides in one pass
    grid = pmf[:n, :, None] * pmf[n:, None, :]
    grid[:, 0, 0] *= np.maximum(0.0, 1.0 - lh * la * rho_eff)
    grid[:, 0, 1] *= np.maximum(0.0, 1.0 + lh * rho_eff)
    grid[:, 1, 0] *= np.maximum(0.0, 1.0 + la * rho_eff)
    grid[:, 1, 1] *= np.maximum(0.0, 1.0 - rho_eff)
    total = grid.sum(axis=(1, 2))
    grid /= np.where(total > 0.0, total, 1.0)[:, None, None]
    grid[:, 0, 0] = np.where(total > 0.0, grid[:, 0, 0], 1.0)  # every cell underflowed (absurd rate): no more goals
    return grid


def _fold(goals_now: np.ndarray) -> np.ndarray:
    """(rows, 11, 23) 0/1 map from remaining goals k to final score min(10, goals_now + k)."""
    return _FOLD_BY_GOALS[np.clip(np.asarray(goals_now, dtype=np.int64), 0, MATRIX_DIM - 1)]


def _scaled(mats: np.ndarray, temperature: np.ndarray) -> np.ndarray:
    """P'[i, j] ~ P[i, j]^(1/T) on the reachable cells, renormalised (rows with T ~ 1 or a single reachable cell are
    left alone)."""
    mask = mats > 0.0
    power = np.where(mask, np.power(np.where(mask, mats, 1.0), (1.0 / temperature)[:, None, None]), 0.0)
    total = power.sum(axis=(1, 2))
    keep = (np.abs(temperature - 1.0) < 1e-4) | (mask.sum(axis=(1, 2)) <= 1) | (total <= 0.0)
    return np.where(keep[:, None, None], mats, power / np.where(total > 0.0, total, 1.0)[:, None, None])


def score_matrices(
    p: InPlayParams,
    lam_home_rem: Any,
    lam_away_rem: Any,
    home_goals: Any,
    away_goals: Any,
    intensity_share: Any,
    minute: Any,
    total_minutes: int = 90,
) -> np.ndarray:
    """(rows, 11, 11) final-score distributions: Dixon-Coles on the remaining goals with rho x `intensity_share`,
    shifted by the current score (10+ folded), temperature-scaled for `minute`."""
    lh = np.atleast_1d(np.asarray(lam_home_rem, dtype=np.float64))
    n = lh.shape[0]

    def _rows(x: Any, dtype: Any = np.float64) -> np.ndarray:
        a = np.asarray(x, dtype=dtype)
        return a if a.shape == (n,) else np.broadcast_to(a, (n,))

    la = _rows(lam_away_rem)
    grids = _remaining_goal_grids(lh, la, p.rho * _rows(intensity_share))
    # fold_home @ grid @ fold_away^T: sum over remaining goals (k, l) landing on final score (i, j)
    mats = _fold(_rows(home_goals, np.int64)) @ grids @ _fold(_rows(away_goals, np.int64)).transpose(0, 2, 1)
    total = mats.sum(axis=(1, 2))
    mats /= np.where(total > 0.0, total, 1.0)[:, None, None]
    return _scaled(mats, np.asarray(temperature_at(_rows(minute), total_minutes, p), dtype=np.float64))


def outcome_probs(mats: np.ndarray) -> np.ndarray:
    """(..., 3) home win / draw / away win from (..., 11, 11) score matrices."""
    return np.stack(
        [np.tril(mats, k=-1).sum(axis=(-2, -1)), np.trace(mats, axis1=-2, axis2=-1), np.triu(mats, k=1).sum(axis=(-2, -1))],
        axis=-1,
    )


def rates(
    p: InPlayParams,
    lam_pre_home: Any,
    lam_pre_away: Any,
    minute: Any,
    home_goals: Any,
    away_goals: Any,
    home_reds: Any,
    away_reds: Any,
    *,
    total_minutes: int = 90,
    added_time: Any = 0,
    live: LiveEvidence | None = None,
) -> Rates:
    """Remaining expected goals per side at `minute` (vectorised over rows)."""
    phi = np.asarray(remaining_share(minute, total_minutes, added_time, p), dtype=np.float64)
    if live is None:
        mult_h = mult_a = np.ones_like(phi)
    else:
        mult_h, mult_a = _live_factors(p, lam_pre_home, lam_pre_away, 1.0 - phi, live)
    gam_h, gam_a = _red_card_factors(p, home_reds, away_reds)
    psi_h, psi_a = _game_state_factors(p, np.asarray(home_goals) - np.asarray(away_goals), minute)
    lam_h = np.asarray(lam_pre_home, dtype=np.float64) * mult_h * phi * gam_h * psi_h
    lam_a = np.asarray(lam_pre_away, dtype=np.float64) * mult_a * phi * gam_a * psi_a
    return Rates(phi=phi, home=lam_h, away=lam_a, live_home=mult_h, live_away=mult_a)


def batch(
    p: InPlayParams,
    lam_pre_home: Any,
    lam_pre_away: Any,
    minute: Any,
    home_goals: Any,
    away_goals: Any,
    home_reds: Any,
    away_reds: Any,
    *,
    total_minutes: int = 90,
    added_time: Any = 0,
    live: LiveEvidence | None = None,
) -> tuple[Rates, np.ndarray]:
    """Rates and (rows, 11, 11) final-score matrices for many match states at once."""
    r = rates(
        p, lam_pre_home, lam_pre_away, minute, home_goals, away_goals, home_reds, away_reds,
        total_minutes=total_minutes, added_time=added_time, live=live,
    )
    mats = score_matrices(p, r.home, r.away, home_goals, away_goals, r.phi, minute, total_minutes)
    return r, mats


def query(
    p: InPlayParams,
    lam_pre_home: float,
    lam_pre_away: float,
    minute: float,
    home_goals: int,
    away_goals: int,
    home_reds: int,
    away_reds: int,
    *,
    total_minutes: int = 90,
    added_time: float = 0,
    live: LiveEvidence | None = None,
) -> tuple[Rates, np.ndarray]:
    """One match state: `batch` with a single row (scalar rates, an (11, 11) matrix)."""
    r, mats = batch(
        p, lam_pre_home, lam_pre_away, np.array([float(minute)]), np.array([home_goals]), np.array([away_goals]),
        np.array([home_reds]), np.array([away_reds]), total_minutes=total_minutes, added_time=added_time, live=live,
    )
    scalar = Rates(*(float(np.asarray(v).reshape(-1)[0]) for v in (r.phi, r.home, r.away, r.live_home, r.live_away)))
    return scalar, mats[0]


def scenario_matrix(
    p: InPlayParams,
    lam_home_rem: float,
    lam_away_rem: float,
    home_goals: int,
    away_goals: int,
    intensity_share: float,
    minute: float,
    total_minutes: int = 90,
) -> np.ndarray:
    """(11, 11) final-score matrix for remaining rates someone modified (a Coach Lab substitution, season records,
    extra time), built exactly like `query`'s."""
    return score_matrices(
        p, np.array([lam_home_rem]), lam_away_rem, home_goals, away_goals, intensity_share, minute, total_minutes
    )[0]


def extra_time_matrix(
    p: InPlayParams,
    lam_pre_home: float,
    lam_pre_away: float,
    extra_time_share: float,
    home_reds: int,
    away_reds: int,
    live_home: float = 1.0,
    live_away: float = 1.0,
    regulation_minutes: int = 90,
) -> np.ndarray:
    """(11, 11) distribution of the goals scored in extra time alone: the pre-match rates x the fitted extra-time
    share of a match's intensity x the red-card and live factors carried over, Dixon-Coles with rho x that share,
    temperature-scaled as at the end of regulation time."""
    gam_h, gam_a = _red_card_factors(p, home_reds, away_reds)
    return scenario_matrix(
        p,
        lam_pre_home * extra_time_share * float(gam_h) * live_home,
        lam_pre_away * extra_time_share * float(gam_a) * live_away,
        0,
        0,
        extra_time_share,
        float(regulation_minutes),
        regulation_minutes,
    )


def expected_goals_between(
    p: InPlayParams,
    lam_pre_home: float,
    lam_pre_away: float,
    minute_start: float,
    minute_end: float,
    home_goals: int,
    away_goals: int,
    home_reds: int,
    away_reds: int,
    *,
    total_minutes: int = 90,
    added_time: float = 0,
    live: LiveEvidence | None = None,
) -> tuple[float, float]:
    """Expected goals per side over [minute_start, minute_end] with the score held: the intensity share of the
    interval, the live factor at its start and the game-state factor at its mid-point."""
    if minute_end <= minute_start:
        return 0.0, 0.0
    phi_start = remaining_share(minute_start, total_minutes, added_time, p)
    d_phi = max(0.0, phi_start - remaining_share(minute_end, total_minutes, added_time, p))
    if live is None:
        mult_h = mult_a = 1.0
    else:
        mh, ma = _live_factors(p, lam_pre_home, lam_pre_away, 1.0 - phi_start, live)
        mult_h, mult_a = float(mh), float(ma)
    gam_h, gam_a = _red_card_factors(p, home_reds, away_reds)
    psi_h, psi_a = _game_state_factors(p, home_goals - away_goals, 0.5 * (minute_start + minute_end))
    return (
        float(lam_pre_home * mult_h * d_phi * gam_h * psi_h),
        float(lam_pre_away * mult_a * d_phi * gam_a * psi_a),
    )


def kickoff_outcome_probs(lam_home: Any, lam_away: Any, rho: float) -> np.ndarray:
    """(rows, 3) Dixon-Coles home win / draw / away win from full-match rates, on the same goal grid as the served
    matrix but without temperature scaling: the likelihood of the pre-match prior fits, which run before the
    temperatures are fitted.

    Equal to `outcome_probs` of the folded `_remaining_goal_grids` matrix from 0-0, in closed form: each outcome's mass
    is a bilinear form of the two Poisson vectors over its cells, then the four Dixon-Coles cells are corrected and
    the total renormalised (the fits call this on millions of rows)."""
    lh = np.maximum(1e-6, np.atleast_1d(np.asarray(lam_home, dtype=np.float64)))
    la = np.maximum(1e-6, np.broadcast_to(np.asarray(lam_away, dtype=np.float64), lh.shape))
    ph, pa = _poisson_pmf(lh), _poisson_pmf(la)
    mass = np.stack([np.einsum("ni,ij,nj->n", ph, m, pa, optimize=True) for m in _KICKOFF_OUTCOME_MASKS], axis=1)
    total = ph.sum(axis=1) * pa.sum(axis=1)
    # (cell, outcome column, Dixon-Coles factor) as in _remaining_goal_grids: 0-0 and 1-1 draws, 0-1 away, 1-0 home
    for (i, j), col, factor in (
        ((0, 0), 1, 1.0 - lh * la * rho),
        ((0, 1), 2, 1.0 + lh * rho),
        ((1, 0), 0, 1.0 + la * rho),
        ((1, 1), 1, np.full(lh.shape, 1.0 - rho)),
    ):
        delta = (np.maximum(0.0, factor) - 1.0) * ph[:, i] * pa[:, j]
        mass[:, col] += delta
        total = total + delta
    out = mass / np.where(total > 0.0, total, 1.0)[:, None]
    out[total <= 0.0] = (0.0, 1.0, 0.0)  # every cell underflowed (absurd rate): stays 0-0
    return out

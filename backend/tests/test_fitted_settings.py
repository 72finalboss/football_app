"""Settings the fit script chooses on validation data rather than taking typed-in values: the Dixon-Coles ρ used to
score candidates (maximum likelihood), the Elo goal-margin power and the international K rule, the rating threshold,
and the vectorised club prior those choices are scored with (it must equal the app's own predict_ids)."""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.stats import poisson

from app.engine.club_ratings import (
    ADJUST_GROUPS,
    MIN_MATCHES_IN_WINDOW,
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    team_id,
)
from app.engine.international_ratings import (
    InternationalPriorConfig,
    InternationalRatingsIndex,
    InternationalResult,
    elo_k_factor,
    elo_margin_multiplier,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fit_and_backtest as fb  # noqa: E402


def _sample_dixon_coles(lh: np.ndarray, la: np.ndarray, rho: float, rng: np.random.Generator, max_g: int = 10) -> tuple[np.ndarray, np.ndarray]:
    g = np.arange(max_g + 1)
    grid = poisson.pmf(g[None, :], lh[:, None])[:, :, None] * poisson.pmf(g[None, :], la[:, None])[:, None, :]
    grid[:, 0, 0] *= 1.0 - lh * la * rho
    grid[:, 0, 1] *= 1.0 + lh * rho
    grid[:, 1, 0] *= 1.0 + la * rho
    grid[:, 1, 1] *= 1.0 - rho
    flat = grid.reshape(len(lh), -1)
    flat /= flat.sum(axis=1, keepdims=True)
    cell = np.minimum((flat.cumsum(axis=1) < rng.random(len(lh))[:, None]).sum(axis=1), flat.shape[1] - 1)
    return (cell // (max_g + 1)).astype(np.float64), (cell % (max_g + 1)).astype(np.float64)


@pytest.mark.parametrize("true_rho", [-0.12, 0.0, 0.08])
def test_fit_dc_rho_recovers_the_simulated_value(true_rho: float) -> None:
    rng = np.random.default_rng(11)
    n = 40_000
    lh, la = rng.uniform(0.8, 2.0, n), rng.uniform(0.6, 1.6, n)
    yh, ya = _sample_dixon_coles(lh, la, true_rho, rng)
    assert fb.fit_dc_rho(yh, ya, lh, la) == pytest.approx(true_rho, abs=0.03)


def test_margin_power_zero_ignores_the_margin_and_one_is_eloratings() -> None:
    assert [elo_margin_multiplier(d) for d in (0, 1, 2, 3, 5)] == [1.0, 1.0, 1.5, 1.75, 2.0]
    assert all(elo_margin_multiplier(d, 0.0) == 1.0 for d in range(8))
    assert elo_margin_multiplier(-4, 0.5) == pytest.approx(math.sqrt(15.0 / 8.0))


def test_club_elo_update_scales_with_the_margin_multiplier() -> None:
    a, b, c, d = (team_id("E0", x) for x in ("Alpha", "Beta", "Gamma", "Delta"))

    def gap(goals: int, power: float) -> float:
        rows = [
            ClubResult(date(2020, 8, 1), a, b, goals, 0, "E0"),
            ClubResult(date(2020, 8, 8), c, d, 0, 0, "E0"),
        ]
        idx = ClubRatingsIndex(rows, config=ClubPriorConfig(elo_margin_power=power))
        elo = idx.elo_before(date(2020, 8, 2))
        return float(elo[idx.tidx[a]] - elo[idx.tidx[b]])

    assert gap(5, 0.0) == pytest.approx(gap(1, 0.0))  # margin ignored
    assert gap(5, 1.0) == pytest.approx(2.0 * gap(1, 1.0))  # eloratings: a 5-goal win counts (11 + 5) / 8 = 2x


def test_international_k_rule_defaults_to_eloratings_exactly() -> None:
    tours = ["FIFA World Cup", "Friendly", "UEFA Euro qualification", "Friendly", "Copa América"]
    rows = [InternationalResult(date(2020, 1, 1) + timedelta(days=i), "Aland", "Bland", 1, 0, t, False) for i, t in enumerate(tours)]
    k_elo = np.array([elo_k_factor(t) for t in tours])
    assert np.array_equal(InternationalRatingsIndex(rows).k, k_elo)  # bit-identical with the defaults
    flat = InternationalRatingsIndex(rows, config=InternationalPriorConfig(elo_k_importance_power=0.0, elo_k_base=25.0))
    assert np.allclose(flat.k, 25.0)  # q = 0: every match type gets k_base
    big = InternationalRatingsIndex(rows, config=InternationalPriorConfig(elo_k_base=40.0))
    assert np.allclose(big.k, k_elo * 40.0 / 30.0)


def test_new_settings_round_trip_from_fitted_params(fitted_block: Callable[..., Any]) -> None:
    club = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"elo": {"margin_power": 0.5}, "min_matches": 1}))
    assert club.elo_margin_power == 0.5 and club.min_matches == 1
    assert ClubPriorConfig.from_fitted(fitted_block("club_prior", {"min_matches": None})).min_matches == MIN_MATCHES_IN_WINDOW
    intl = InternationalPriorConfig.from_fitted(
        fitted_block("international_prior", {"elo": {"k_base": 25, "k_importance_power": 0.5, "margin_power": 1.5}, "min_matches": 2})
    )
    assert (intl.elo_k_base, intl.elo_k_importance_power, intl.elo_margin_power, intl.min_matches) == (25.0, 0.5, 1.5, 2)


def _league(start: date, seasons: int = 3, seed: int = 5) -> list[ClubResult]:
    """Double round-robin E0 seasons; 'Late' joins E0 in the last season (its first matches have no history)."""
    rng = np.random.default_rng(seed)
    strength = {"Alpha": 0.5, "Beta": 0.15, "Gamma": -0.1, "Delta": -0.45}
    rows: list[ClubResult] = []
    d = start
    for s in range(seasons):
        clubs = dict(strength, Late=0.05) if s == seasons - 1 else strength
        for h in clubs:
            for a in clubs:
                if h == a:
                    continue
                lh, la = math.exp(0.3 + clubs[h] - clubs[a]), math.exp(0.05 + clubs[a] - clubs[h])
                rows.append(ClubResult(d, team_id("E0", h), team_id("E0", a), int(rng.poisson(lh)), int(rng.poisson(la)), "E0"))
                d += timedelta(days=4)
    return rows


@pytest.mark.parametrize("threshold", [0, 3, 8])
@pytest.mark.parametrize("adjusted", [False, True])
def test_vectorised_club_prior_equals_predict_ids_at_every_threshold(threshold: int, adjusted: bool) -> None:
    cfg = ClubPriorConfig(glm_l2_tau=1.0, min_matches=threshold)
    if adjusted:
        cfg = replace(cfg, adjust_groups=ADJUST_GROUPS, adjust_coefs=(0.05, 0.02, -0.03, 0.04), form_matches=4)
    idx = ClubRatingsIndex(_league(date(2020, 8, 1)), config=cfg)
    rows = np.where(idx.d >= date(2020, 10, 1).toordinal())[0]  # every row has some league history before it
    log_lh, log_la, n_min = fb.club_prior_log_lambdas(idx, rows)
    assert (n_min == 0).any() and (n_min >= 8).any()  # both sides of every threshold are exercised
    for j, k in enumerate(rows.tolist()):
        got = idx.predict_ids(idx.teams[idx.hi[k]], idx.teams[idx.ai[k]], date.fromordinal(int(idx.d[k])))
        if n_min[j] < threshold:
            assert got is None
        else:
            assert got is not None
            assert math.log(got[0]) == pytest.approx(log_lh[j], abs=1e-12)
            assert math.log(got[1]) == pytest.approx(log_la[j], abs=1e-12)


def test_window_count_shortcut_equals_the_glm_counts() -> None:
    idx = ClubRatingsIndex(_league(date(2020, 8, 1)), config=ClubPriorConfig(glm_l2_tau=1.0, glm_window_days=120, glm_refit_step_days=7))
    rows = np.where(idx.d >= date(2020, 10, 1).toordinal())[0]
    _comp, n_min = fb._club_glm_components(idx, rows)
    assert np.array_equal(fb._min_window_counts(idx, rows, 120, step=7), n_min)
    assert len(np.unique(n_min)) > 3  # the short window makes the counts vary


def test_a_shootout_kick_saved_onto_the_post_is_a_save() -> None:
    kicks = [[("A", "Goal"), ("B", "Saved to Post"), ("A", "Saved")], [("C", "Post"), ("D", "Off T")]]
    assert fb.shootout_rates(kicks) == {"n_shootouts": 2, "kicks": 5, "conversion_rate": 0.2, "keeper_save_share": 0.4}


def test_first_kicker_rate_counts_only_recorded_shootouts_before_the_cut() -> None:
    """Plan 07, item 12: the first-kicker rate comes from martj42's shoot-outs that record who kicked first."""
    rows = [
        "date,home_team,away_team,winner,first_shooter",
        "2010-06-01,A,B,A,A",  # first kicker wins
        "2012-06-01,A,B,B,A",  # first kicker loses
        "2014-06-01,A,B,A,A",
        "2015-06-01,A,B,A,",  # not recorded: left out
        "2016-06-01,A,B,A,C",  # a team not in the match: left out
        "2024-06-01,A,B,B,B",  # after the cut: the check
    ]
    got = fb.fit_first_kicker("\n".join(rows) + "\n", "2023-01-01")
    assert (got["n_shootouts"], got["win_rate"], got["se"]) == (3, 0.6667, round(math.sqrt(2 / 27), 4))
    assert (got["n_shootouts_after"], got["win_rate_after"]) == (1, 1.0)


def test_xg_l2_strength_is_chosen_out_of_fold() -> None:
    """Plan 07, item 12: the xG model's L2 strength comes from 5-fold cross-validation grouped by match, not 0.20."""
    rng = np.random.default_rng(7)
    n = 4000
    x = np.column_stack(
        [np.ones(n), rng.uniform(5, 30, n), rng.uniform(0.1, 1.2, n), np.zeros(n), rng.integers(0, 2, n),
         rng.integers(0, 2, n), rng.integers(0, 2, n)]
    ).astype(np.float64)
    x[:, 3] = x[:, 1] * x[:, 2]
    w_true = np.array([-0.5, -0.12, 1.0, 0.0, -0.8, 0.3, -0.2])
    y = (rng.uniform(size=n) < 1 / (1 + np.exp(-(x @ w_true)))).astype(np.float64)
    groups = np.repeat(np.arange(n // 20), 20)
    best, table = fb.choose_xg_l2(x, y, groups, grid=(0.0, 1.0, 1e4))
    assert set(table) == {"0", "1", "10000"}
    assert best in (0.0, 1.0) and table["10000"] > table["0"]  # shrinking every weight to 0 fits worse


def test_the_recent_stoppage_weight_is_served_only_beyond_noise() -> None:
    # plan 07, item 12: the in-play settings are fitted with the training matches' weight
    training = {"weight_per_min": 0.0137, "weight_se": 0.0009}
    assert fb.served_stoppage_weight(training, {"weight_per_min": 0.0131, "weight_se": 0.0003}) == 0.0137
    assert fb.served_stoppage_weight(training, {"weight_per_min": 0.0110, "weight_se": 0.0003}) == 0.0110

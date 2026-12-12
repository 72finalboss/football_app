"""Pre-match expected goals from season records (matches played, goals for, goals against).

Uses the in-competition fallback model fitted in `scripts/fit_and_backtest.py` (`club_prior.season_fallback`):
attack = (GF + k_team * m) / (MP + k_team) / m, defence = (GA + k_team * m) / (MP + k_team) / m, with m the mean
goals per side and k_team the fitted shrinkage (in matches); lambda_H = home mean x attack_H x defence_A and
lambda_A = away mean x attack_A x defence_H. Only the two teams' records are known here, so the competition
means are the fitted global home / away goal means.
"""

from __future__ import annotations

from app.engine.calibration_loader import get_calibrated_params
from app.engine.club_ratings import SeasonFallbackConfig, _SeasonStats
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.schemas.match_schema import TeamSeasonStatsInput, TeamStrengthConvertResponse


def compute_lambdas_from_season_stats(
    home_stats: TeamSeasonStatsInput,
    away_stats: TeamSeasonStatsInput,
) -> TeamStrengthConvertResponse:
    cal = get_calibrated_params()
    cfg = SeasonFallbackConfig.from_calibrated_params(cal)
    m = 0.5 * (cfg.global_home_goals + cfg.global_away_goals)

    st = _SeasonStats()
    for key, rec in (("home", home_stats), ("away", away_stats)):
        mp = int(rec.matches_played)
        st.n[key] = mp
        # a missing total = an average record (attack / defence factor 1)
        st.gf[key] = float(rec.goals_for) if rec.goals_for is not None else mp * m
        st.ga[key] = float(rec.goals_against) if rec.goals_against is not None else mp * m
    raw_h, raw_a = st.pair("home", "away", cfg.global_home_goals, cfg.global_away_goals, cfg.k_team, cfg.k_base)
    lam_h, lam_a = round(raw_h, 2), round(raw_a, 2)

    delta_grid = remaining_goals_distribution(lam_h, lam_a, rho_effective=float(cal["dixon_coles_rho"]))
    matrix = build_score_matrix_11x11(delta_grid, home_goals=0, away_goals=0)
    kickoff_probs = aggregate_match_probabilities(matrix)
    top_scores = extract_top_exact_scores(matrix, top_k=3)
    best_sc = top_scores[0] if top_scores else None
    sc_vi = f" · Tỉ số dễ xảy ra nhất: {best_sc.score} ({best_sc.probability * 100:.1f}%)" if best_sc else ""
    sc_en = f" · #1 Score: {best_sc.score} ({best_sc.probability * 100:.1f}%)" if best_sc else ""
    return TeamStrengthConvertResponse(
        lambda_home_pre=lam_h,
        lambda_away_pre=lam_a,
        kickoff_probabilities=kickoff_probs,
        most_likely_score=best_sc,
        top_scores=top_scores,
        rating_summary_vi=(
            f"Mô hình mùa giải đã hiệu chỉnh (co về trung bình {cfg.k_team:g} trận) từ "
            f"{home_stats.matches_played} & {away_stats.matches_played} trận: λ₀ = ({lam_h:.2f}, {lam_a:.2f}){sc_vi}."
        ),
        rating_summary_en=(
            f"Fitted season model (shrunk by {cfg.k_team:g} average matches) from "
            f"{home_stats.matches_played} & {away_stats.matches_played} MP: λ₀ = ({lam_h:.2f}, {lam_a:.2f}){sc_en}."
        ),
    )

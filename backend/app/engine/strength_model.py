"""Empirical Season-Stats (MP, GF, GA / xG90) & Team Rating (1–100) Pre-Match Expected Goals Model."""

from __future__ import annotations

import math

from app.engine.calibration_loader import get_calibrated_params
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.schemas.match_schema import TeamSeasonStatsInput, TeamStrengthConvertResponse

BASELINE_LEAGUE_XG = 1.36  # Average goals per side in top-flight football


def compute_lambdas_from_season_stats(
    home_stats: TeamSeasonStatsInput,
    away_stats: TeamSeasonStatsInput,
    league_avg_goals: float = BASELINE_LEAGUE_XG,
    home_advantage: float = 1.09,
) -> TeamStrengthConvertResponse:
    """
    Compute Empirical-Bayes shrunk pre-match (lambda_H^0, lambda_A^0) from real season records:
    Matches Played (MP), Goals For (GF), Goals Against (GA) and/or xG/90, xGA/90.

    Applies Gamma-Poisson shrinkage equivalent to k0 = 5.0 league-average matches so early-season
    small samples (e.g. 2-3 matches) do not overfit extreme goal counts.
    """
    lg_mu = max(0.75, min(2.40, float(league_avg_goals)))
    hfa = max(1.0, min(1.30, float(home_advantage)))
    prior_m = 5.0

    def _shrunk_rates(st: TeamSeasonStatsInput) -> tuple[float, float]:
        mp = float(max(1, st.matches_played))
        gf_rate: float | None = (float(st.goals_for) / mp) if st.goals_for is not None else None
        ga_rate: float | None = (float(st.goals_against) / mp) if st.goals_against is not None else None
        xgf_rate = float(st.xg_for_per90) if st.xg_for_per90 is not None else None
        xga_rate = float(st.xga_per90) if st.xga_per90 is not None else None

        if xgf_rate is not None and gf_rate is not None:
            raw_att = 0.68 * xgf_rate + 0.32 * gf_rate
        elif xgf_rate is not None:
            raw_att = xgf_rate
        elif gf_rate is not None:
            raw_att = gf_rate
        else:
            raw_att = lg_mu

        if xga_rate is not None and ga_rate is not None:
            raw_def = 0.68 * xga_rate + 0.32 * ga_rate
        elif xga_rate is not None:
            raw_def = xga_rate
        elif ga_rate is not None:
            raw_def = ga_rate
        else:
            raw_def = lg_mu

        att_shrunk = (mp * raw_att + prior_m * lg_mu) / (mp + prior_m)
        def_shrunk = (mp * raw_def + prior_m * lg_mu) / (mp + prior_m)
        return att_shrunk, def_shrunk

    h_att, h_def = _shrunk_rates(home_stats)
    a_att, a_def = _shrunk_rates(away_stats)

    # Multiplicative Dixon-Coles pre-match rate: (Attack_i * Defense_j / League_Avg) * HFA
    raw_h = (h_att * a_def / lg_mu) * math.sqrt(hfa)
    raw_a = (a_att * h_def / lg_mu) / math.sqrt(hfa)

    lam_h = round(max(0.25, min(4.20, raw_h)), 2)
    lam_a = round(max(0.25, min(4.20, raw_a)), 2)

    rho = float(get_calibrated_params().get("dixon_coles_rho", -0.1017))
    delta_grid = remaining_goals_distribution(lam_h, lam_a, rho_effective=rho)
    matrix = build_score_matrix_11x11(delta_grid, home_goals=0, away_goals=0)
    kickoff_probs = aggregate_match_probabilities(matrix)
    top_scores = extract_top_exact_scores(matrix, top_k=3)
    best_sc = top_scores[0] if top_scores else None
    sc_txt = f" · Tỉ số dễ xảy ra nhất: {best_sc.score} ({best_sc.probability * 100:.1f}%)" if best_sc else ""
    sc_en = f" · #1 Score: {best_sc.score} ({best_sc.probability * 100:.1f}%)" if best_sc else ""

    sum_vi = (
        f"Hiệu chỉnh Empirical-Bayes từ thống kê mùa giải ({home_stats.matches_played} & {away_stats.matches_played} trận): "
        f"λ₀ = ({lam_h:.2f}, {lam_a:.2f}){sc_txt}."
    )
    sum_en = (
        f"Empirical-Bayes priors from season stats ({home_stats.matches_played} & {away_stats.matches_played} MP): "
        f"λ₀ = ({lam_h:.2f}, {lam_a:.2f}){sc_en}."
    )

    return TeamStrengthConvertResponse(
        lambda_home_pre=lam_h,
        lambda_away_pre=lam_a,
        kickoff_probabilities=kickoff_probs,
        most_likely_score=best_sc,
        top_scores=top_scores,
        rating_summary_vi=sum_vi,
        rating_summary_en=sum_en,
    )


def compute_lambdas_from_team_ratings(
    home_attack: int,
    home_defense: int,
    away_attack: int,
    away_defense: int,
    home_advantage: float = 1.12,
    home_season_stats: TeamSeasonStatsInput | None = None,
    away_season_stats: TeamSeasonStatsInput | None = None,
    league_avg_goals: float = BASELINE_LEAGUE_XG,
) -> TeamStrengthConvertResponse:
    """Convert Season Stats (MP, GF, GA / xG90) OR Attack & Defense ratings (1–100) into pre-match xG."""
    if home_season_stats is not None and away_season_stats is not None:
        return compute_lambdas_from_season_stats(
            home_stats=home_season_stats,
            away_stats=away_season_stats,
            league_avg_goals=league_avg_goals,
            home_advantage=home_advantage,
        )

    h_att = max(1, min(100, int(home_attack)))
    h_def = max(1, min(100, int(home_defense)))
    a_att = max(1, min(100, int(away_attack)))
    a_def = max(1, min(100, int(away_defense)))
    hfa = max(1.0, min(1.35, float(home_advantage)))

    raw_h = BASELINE_LEAGUE_XG * math.exp(0.022 * (h_att - 75) - 0.020 * (a_def - 75)) * hfa
    raw_a = BASELINE_LEAGUE_XG * math.exp(0.022 * (a_att - 75) - 0.020 * (h_def - 75)) / math.sqrt(hfa)

    lam_h = round(max(0.25, min(4.20, raw_h)), 2)
    lam_a = round(max(0.25, min(4.20, raw_a)), 2)

    rho = float(get_calibrated_params().get("dixon_coles_rho", -0.1017))
    delta_grid = remaining_goals_distribution(lam_h, lam_a, rho_effective=rho)
    matrix = build_score_matrix_11x11(delta_grid, home_goals=0, away_goals=0)
    kickoff_probs = aggregate_match_probabilities(matrix)
    top_scores = extract_top_exact_scores(matrix, top_k=3)
    best_sc = top_scores[0] if top_scores else None

    if lam_h - lam_a >= 0.55:
        sum_vi = f"Chủ nhà vượt trội rõ rệt về sức mạnh công/thủ (xG kỳ vọng {lam_h:.2f} vs {lam_a:.2f})."
        sum_en = f"Home side holds a clear attacking/defensive edge (expected xG {lam_h:.2f} vs {lam_a:.2f})."
    elif lam_a - lam_h >= 0.55:
        sum_vi = f"Đội khách được đánh giá cao hơn dù thi đấu sân khách (xG {lam_h:.2f} vs {lam_a:.2f})."
        sum_en = f"Away side enters stronger despite playing on the road (expected xG {lam_h:.2f} vs {lam_a:.2f})."
    else:
        sum_vi = f"Thế trận cân bằng dựa trên chỉ số công–thủ (xG đầu trận {lam_h:.2f} vs {lam_a:.2f})."
        sum_en = f"Evenly matched tactical profile based on attack/defense ratings (xG {lam_h:.2f} vs {lam_a:.2f})."

    return TeamStrengthConvertResponse(
        lambda_home_pre=lam_h,
        lambda_away_pre=lam_a,
        kickoff_probabilities=kickoff_probs,
        most_likely_score=best_sc,
        top_scores=top_scores,
        rating_summary_vi=sum_vi,
        rating_summary_en=sum_en,
    )

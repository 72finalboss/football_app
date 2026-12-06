"""Pure football Team Attack & Defense Rating (1–100) to pre-match expected goals (lambda_H, lambda_A) model."""

from __future__ import annotations

import math

from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import aggregate_match_probabilities, build_score_matrix_11x11
from app.schemas.match_schema import TeamStrengthConvertResponse

BASELINE_LEAGUE_XG = 1.35  # Average goals per side in top-flight football


def compute_lambdas_from_team_ratings(
    home_attack: int,
    home_defense: int,
    away_attack: int,
    away_defense: int,
    home_advantage: float = 1.12,
) -> TeamStrengthConvertResponse:
    """Convert pure football Attack & Defense ratings (1–100) into pre-match expected goals.

    Rating 75 represents an average top-flight unit. Each +10 rating points in attack
    (or -10 in opponent defense) multiplies scoring expectancy smoothly via an exponential
    log-linear strength curve, with a configurable home-pitch advantage multiplier.
    """
    h_att = max(1, min(100, int(home_attack)))
    h_def = max(1, min(100, int(home_defense)))
    a_att = max(1, min(100, int(away_attack)))
    a_def = max(1, min(100, int(away_defense)))
    hfa = max(1.0, min(1.35, float(home_advantage)))

    # Log-linear strength model centered around 75
    raw_h = BASELINE_LEAGUE_XG * math.exp(0.022 * (h_att - 75) - 0.020 * (a_def - 75)) * hfa
    raw_a = BASELINE_LEAGUE_XG * math.exp(0.022 * (a_att - 75) - 0.020 * (h_def - 75)) / math.sqrt(hfa)

    lam_h = round(max(0.25, min(4.20, raw_h)), 2)
    lam_a = round(max(0.25, min(4.20, raw_a)), 2)

    delta_grid = remaining_goals_distribution(lam_h, lam_a, rho_effective=-0.10)
    matrix = build_score_matrix_11x11(delta_grid, home_goals=0, away_goals=0)
    kickoff_probs = aggregate_match_probabilities(matrix)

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
        rating_summary_vi=sum_vi,
        rating_summary_en=sum_en,
    )

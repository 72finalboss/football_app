"""Core TrajectoryEngine implementing tr.query(minute, ...) for live & counterfactual analysis."""

from __future__ import annotations

import math

from app.engine.markov_red_card import (
    game_state_multiplier,
    phi_time,
    phi_time_interval,
    red_card_multiplier,
)
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_score_matrix_11x11,
    extract_top_exact_scores,
)
from app.schemas.match_schema import (
    MatchEvent,
    MatchStateSnapshot,
    RemainingXG,
    TrajectoryQueryResult,
)


class TrajectoryEngine:
    """
    Quantitative Live Win-Probability & Exact Score Engine (`tr`).

    Combines Time-Inhomogeneous Bivariate Poisson goal arrival, Dixon-Coles low-score
    correlation, Markov red-card scoring modulation, and Dixon-Robinson game-state urgency.
    """

    def __init__(
        self,
        lambda_home_pre: float = 1.55,
        lambda_away_pre: float = 1.20,
        rho: float = -0.10,
        total_minutes: int = 90,
        beta_self: float = 0.38,
        beta_opp: float = 0.28,
        events: list[MatchEvent] | None = None,
    ) -> None:
        self.lambda_home_pre = max(0.05, float(lambda_home_pre))
        self.lambda_away_pre = max(0.05, float(lambda_away_pre))
        self.rho = float(rho)
        self.total_minutes = max(1, int(total_minutes))
        self.beta_self = float(beta_self)
        self.beta_opp = float(beta_opp)
        self.events: list[MatchEvent] = sorted(
            list(events or []),
            key=lambda e: (e.minute, e.added_minute),
        )

    def infer_state_at_minute(
        self,
        minute: float,
        inclusive: bool = True,
    ) -> MatchStateSnapshot:
        """Infer cumulative goals and red cards from match event timeline up to `minute`."""
        h_goals = 0
        a_goals = 0
        h_reds = 0
        a_reds = 0
        for ev in self.events:
            eff_min = ev.minute + ev.added_minute
            cond = eff_min <= minute + 1e-9 if inclusive else eff_min < minute - 1e-9
            if not cond:
                continue
            if ev.type == "goal":
                if ev.team == "home":
                    h_goals += 1
                else:
                    a_goals += 1
            elif ev.type == "red_card":
                if ev.team == "home":
                    h_reds += 1
                else:
                    a_reds += 1
        return MatchStateSnapshot(
            home_goals=h_goals,
            away_goals=a_goals,
            home_reds=h_reds,
            away_reds=a_reds,
        )

    def remaining_expected_goals(
        self,
        minute: float,
        home_goals: int,
        away_goals: int,
        home_reds: int,
        away_reds: int,
        added_time: int = 0,
    ) -> tuple[float, float, float]:
        """Return (phi, Lambda_H(t), Lambda_A(t)) for remaining match time [t, T]."""
        phi = phi_time(minute, total_minutes=self.total_minutes, added_time=added_time)
        if phi <= 0.0:
            return 0.0, 0.0, 0.0

        gamma_h, gamma_a = red_card_multiplier(
            home_reds=home_reds,
            away_reds=away_reds,
            beta_self=self.beta_self,
            beta_opp=self.beta_opp,
        )
        psi_h, psi_a = game_state_multiplier(
            home_goals=home_goals,
            away_goals=away_goals,
            minute=minute,
            total_minutes=self.total_minutes,
            added_time=added_time,
        )

        lam_h = self.lambda_home_pre * phi * gamma_h * psi_h
        lam_a = self.lambda_away_pre * phi * gamma_a * psi_a
        return phi, lam_h, lam_a

    def hold_score_survival_probability(
        self,
        minute_start: float,
        minute_end: float,
        home_goals: int,
        away_goals: int,
        home_reds: int = 0,
        away_reds: int = 0,
        added_time: int = 0,
    ) -> float:
        """
        Probability that NO goals are scored by either side across [minute_start, minute_end]:
          P(no goal in [t1, t2]) = exp(-(Delta Lambda_H + Delta Lambda_A)).
        """
        if minute_end <= minute_start:
            return 1.0
        delta_phi = phi_time_interval(
            minute_start,
            minute_end,
            total_minutes=self.total_minutes,
            added_time=added_time,
        )
        mid_minute = 0.5 * (minute_start + minute_end)
        gamma_h, gamma_a = red_card_multiplier(
            home_reds=home_reds,
            away_reds=away_reds,
            beta_self=self.beta_self,
            beta_opp=self.beta_opp,
        )
        psi_h, psi_a = game_state_multiplier(
            home_goals=home_goals,
            away_goals=away_goals,
            minute=mid_minute,
            total_minutes=self.total_minutes,
            added_time=added_time,
        )
        delta_lam_h = self.lambda_home_pre * delta_phi * gamma_h * psi_h
        delta_lam_a = self.lambda_away_pre * delta_phi * gamma_a * psi_a
        return round(math.exp(-(delta_lam_h + delta_lam_a)), 6)

    def query(
        self,
        minute: float,
        home_goals: int | None = None,
        away_goals: int | None = None,
        home_reds: int | None = None,
        away_reds: int | None = None,
        added_time: int = 0,
        top_k_scores: int = 5,
    ) -> TrajectoryQueryResult:
        """
        Query win/draw/away probabilities and the exact 11x11 score matrix at `minute`.

        - If score/red-card arguments are omitted, state is inferred from `self.events` up to `minute`.
        - If supplied, computes the counterfactual ("What-If") distribution at `minute`.
        """
        t = max(0.0, float(minute))
        inferred = self.infer_state_at_minute(t, inclusive=True)

        g_h = inferred.home_goals if home_goals is None else max(0, int(home_goals))
        g_a = inferred.away_goals if away_goals is None else max(0, int(away_goals))
        r_h = inferred.home_reds if home_reds is None else max(0, int(home_reds))
        r_a = inferred.away_reds if away_reds is None else max(0, int(away_reds))

        phi, lam_h, lam_a = self.remaining_expected_goals(
            minute=t,
            home_goals=g_h,
            away_goals=g_a,
            home_reds=r_h,
            away_reds=r_a,
            added_time=added_time,
        )

        rho_t = self.rho * phi
        delta_grid = remaining_goals_distribution(
            lambda_home_rem=lam_h,
            lambda_away_rem=lam_a,
            rho_effective=rho_t,
        )
        matrix_11x11 = build_score_matrix_11x11(
            delta_grid=delta_grid,
            home_goals=g_h,
            away_goals=g_a,
        )
        probs = aggregate_match_probabilities(matrix_11x11)
        top_scores = extract_top_exact_scores(matrix_11x11, top_k=top_k_scores)

        rounded_matrix = [
            [round(float(val), 6) for val in row]
            for row in matrix_11x11
        ]

        return TrajectoryQueryResult(
            minute=round(t, 2),
            added_time=max(0, int(added_time)),
            phi_time=round(phi, 6),
            state=MatchStateSnapshot(
                home_goals=g_h,
                away_goals=g_a,
                home_reds=r_h,
                away_reds=r_a,
            ),
            remaining_xg=RemainingXG(
                home=round(lam_h, 4),
                away=round(lam_a, 4),
            ),
            probabilities=probs,
            score_matrix_11x11=rounded_matrix,
            top_exact_scores=top_scores,
        )

"""Core TrajectoryEngine implementing tr.query(minute, ...) with Calibrated Exact Scoreline Prediction."""

from __future__ import annotations

import math

from app.engine.bayesian_live_stats import compute_bayesian_lambda_multipliers
from app.engine.calibration_loader import default_prematch_lambdas, get_calibrated_params
from app.engine.markov_red_card import (
    game_state_multiplier,
    phi_time,
    phi_time_interval,
    red_card_multiplier,
)
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    apply_temperature_scaling_11x11,
    build_score_matrix_11x11,
    build_scoreline_prediction_summary,
    extract_top_exact_scores,
    get_time_bucket_temperature,
)
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    RemainingXG,
    TrajectoryQueryResult,
)


class TrajectoryEngine:
    """
    Quantitative Live Win-Probability & Exact Scoreline Engine (`tr`).

    Combines StatsBomb-calibrated Time-Inhomogeneous Bivariate Poisson goal arrival,
    Dixon-Coles low-score correlation, Markov red-card scoring modulation,
    Dixon-Robinson game-state urgency, Empirical-Bayes live telemetry updating,
    and explicit Exact Scoreline Probability Distribution forecasting.
    """

    def __init__(
        self,
        lambda_home_pre: float | None = None,
        lambda_away_pre: float | None = None,
        rho: float | None = None,
        total_minutes: int = 90,
        beta_self: float | None = None,
        beta_opp: float | None = None,
        events: list[MatchEvent] | None = None,
        live_stats: LiveTacticalStats | None = None,
    ) -> None:
        cal = get_calibrated_params()
        d_h, d_a = default_prematch_lambdas()
        self.lambda_home_pre = float(d_h if lambda_home_pre is None else lambda_home_pre)
        self.lambda_away_pre = float(d_a if lambda_away_pre is None else lambda_away_pre)
        for lam in (self.lambda_home_pre, self.lambda_away_pre):
            if not math.isfinite(lam) or lam < 0.0:  # a rate of 0 is valid (Poisson mass at 0 goals)
                raise ValueError(f"pre-match goal rate must be finite and >= 0, got {lam}")
        self.rho = float(cal["dixon_coles_rho"]) if rho is None else float(rho)
        self.total_minutes = max(1, int(total_minutes))
        self.beta_self = float(cal["red_card_beta_self"]) if beta_self is None else float(beta_self)
        self.beta_opp = float(cal["red_card_beta_opp"]) if beta_opp is None else float(beta_opp)
        self.live_stats = live_stats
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
        use_live_stats: bool = True,
        live_stats_override: LiveTacticalStats | None = None,
    ) -> tuple[float, float, float, float, float]:
        """Return (phi, Lambda_H(t), Lambda_A(t), bayes_mult_H, bayes_mult_A) for [t, T]."""
        phi = phi_time(minute, total_minutes=self.total_minutes, added_time=added_time)
        stats_obj = (
            live_stats_override if live_stats_override is not None else (self.live_stats if use_live_stats else None)
        )
        bayes_h, bayes_a, _ = compute_bayesian_lambda_multipliers(
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            minute=minute,
            live_stats=stats_obj,
            total_minutes=self.total_minutes,
            added_time=added_time,
        )
        if phi <= 0.0:
            return 0.0, 0.0, 0.0, bayes_h, bayes_a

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

        lam_h = self.lambda_home_pre * bayes_h * phi * gamma_h * psi_h
        lam_a = self.lambda_away_pre * bayes_a * phi * gamma_a * psi_a
        return phi, lam_h, lam_a, bayes_h, bayes_a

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
        bayes_h, bayes_a, _ = compute_bayesian_lambda_multipliers(
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            minute=minute_start,
            live_stats=self.live_stats,
            total_minutes=self.total_minutes,
            added_time=added_time,
        )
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
        delta_lam_h = self.lambda_home_pre * bayes_h * delta_phi * gamma_h * psi_h
        delta_lam_a = self.lambda_away_pre * bayes_a * delta_phi * gamma_a * psi_a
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
        use_live_stats: bool = True,
        live_stats_override: LiveTacticalStats | None = None,
    ) -> TrajectoryQueryResult:
        """
        Query win/draw/away probabilities, 11x11 score matrix, and explicit Exact Scoreline Prediction.
        """
        t = max(0.0, float(minute))
        inferred = self.infer_state_at_minute(t, inclusive=True)

        g_h = inferred.home_goals if home_goals is None else max(0, int(home_goals))
        g_a = inferred.away_goals if away_goals is None else max(0, int(away_goals))
        r_h = inferred.home_reds if home_reds is None else max(0, int(home_reds))
        r_a = inferred.away_reds if away_reds is None else max(0, int(away_reds))

        phi, lam_h, lam_a, bayes_h, bayes_a = self.remaining_expected_goals(
            minute=t,
            home_goals=g_h,
            away_goals=g_a,
            home_reds=r_h,
            away_reds=r_a,
            added_time=added_time,
            use_live_stats=use_live_stats,
            live_stats_override=live_stats_override,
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
        temp_t = get_time_bucket_temperature(minute=t, total_minutes=self.total_minutes)
        matrix_11x11 = apply_temperature_scaling_11x11(matrix_11x11, temperature=temp_t)
        probs = aggregate_match_probabilities(matrix_11x11)
        top_scores = extract_top_exact_scores(matrix_11x11, top_k=max(5, top_k_scores))

        stats_obj = (
            live_stats_override if live_stats_override is not None else (self.live_stats if use_live_stats else None)
        )
        if stats_obj is not None and (stats_obj.home_xg > 0.0 or stats_obj.away_xg > 0.0 or t > 0.0):
            elapsed_xg_h = stats_obj.home_xg
            elapsed_xg_a = stats_obj.away_xg
        else:
            elapsed_xg_h = (1.0 - phi) * self.lambda_home_pre
            elapsed_xg_a = (1.0 - phi) * self.lambda_away_pre

        scoreline_pred = build_scoreline_prediction_summary(
            matrix_11x11=matrix_11x11,
            home_goals=g_h,
            away_goals=g_a,
            lam_home_rem=lam_h,
            lam_away_rem=lam_a,
            elapsed_xg_home=elapsed_xg_h,
            elapsed_xg_away=elapsed_xg_a,
        )

        rounded_matrix = [[round(float(val), 6) for val in row] for row in matrix_11x11]

        return TrajectoryQueryResult(
            minute=round(t, 2),
            added_time=max(0, int(added_time)),
            total_minutes=self.total_minutes,
            phi_time=round(phi, 6),
            bayesian_multiplier_home=bayes_h,
            bayesian_multiplier_away=bayes_a,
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
            top_exact_scores=top_scores[:top_k_scores],
            scoreline_prediction=scoreline_pred,
        )

"""TrajectoryEngine: `tr.query(minute, ...)` for one match, on top of the in-play model (`inplay_model.py`)."""

from __future__ import annotations

import math

import numpy as np

from app.engine import inplay_model
from app.engine.bayesian_live_stats import live_evidence
from app.engine.fitted_params import default_prematch_lambdas
from app.engine.score_matrix import (
    aggregate_match_probabilities,
    build_scoreline_prediction_summary,
    extract_top_exact_scores,
)
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    RemainingXG,
    TrajectoryQueryResult,
)


class TrajectoryEngine:
    """One match's pre-match rates, timeline and live statistics; queries go through the in-play model."""

    def __init__(
        self,
        lambda_home_pre: float | None = None,
        lambda_away_pre: float | None = None,
        total_minutes: int = 90,
        events: list[MatchEvent] | None = None,
        live_stats: LiveTacticalStats | None = None,
    ) -> None:
        d_h, d_a = default_prematch_lambdas()
        self.lambda_home_pre = float(d_h if lambda_home_pre is None else lambda_home_pre)
        self.lambda_away_pre = float(d_a if lambda_away_pre is None else lambda_away_pre)
        for lam in (self.lambda_home_pre, self.lambda_away_pre):
            if not math.isfinite(lam) or lam < 0.0:  # a rate of 0 is valid (Poisson mass at 0 goals)
                raise ValueError(f"pre-match goal rate must be finite and >= 0, got {lam}")
        self.params = inplay_model.fitted()
        self.total_minutes = max(1, int(total_minutes))
        self.live_stats = live_stats
        self.events: list[MatchEvent] = sorted(
            events or [],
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

    def evaluate(
        self,
        minute: float,
        home_goals: int,
        away_goals: int,
        home_reds: int,
        away_reds: int,
        added_time: int = 0,
        use_live_stats: bool = True,
        live_stats_override: LiveTacticalStats | None = None,
    ) -> tuple[inplay_model.Rates, np.ndarray]:
        """Unrounded remaining rates and (11, 11) final-score matrix for an explicit state."""
        stats = live_stats_override if live_stats_override is not None else (self.live_stats if use_live_stats else None)
        return inplay_model.query(
            self.params, self.lambda_home_pre, self.lambda_away_pre, minute, home_goals, away_goals, home_reds,
            away_reds, total_minutes=self.total_minutes, added_time=added_time, live=live_evidence(stats),
        )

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
        """P(no goal by either side in [minute_start, minute_end]) = exp(-(expected goals in the interval))."""
        lam_h, lam_a = inplay_model.expected_goals_between(
            self.params, self.lambda_home_pre, self.lambda_away_pre, minute_start, minute_end, home_goals,
            away_goals, home_reds, away_reds, total_minutes=self.total_minutes, added_time=added_time,
            live=live_evidence(self.live_stats),
        )
        return round(math.exp(-(lam_h + lam_a)), 6)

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
        """Win / draw / loss, the 11x11 final-score matrix and the scoreline prediction at `minute` (state inferred
        from the timeline unless given)."""
        t = max(0.0, float(minute))
        inferred = self.infer_state_at_minute(t, inclusive=True)

        g_h = inferred.home_goals if home_goals is None else max(0, int(home_goals))
        g_a = inferred.away_goals if away_goals is None else max(0, int(away_goals))
        r_h = inferred.home_reds if home_reds is None else max(0, int(home_reds))
        r_a = inferred.away_reds if away_reds is None else max(0, int(away_reds))

        rates, matrix_11x11 = self.evaluate(
            t, g_h, g_a, r_h, r_a, added_time=added_time, use_live_stats=use_live_stats,
            live_stats_override=live_stats_override,
        )
        phi, lam_h, lam_a = rates.phi, rates.home, rates.away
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
            bayesian_multiplier_home=round(rates.live_home, 4),
            bayesian_multiplier_away=round(rates.live_away, 4),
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

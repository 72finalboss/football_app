"""Counterfactual What-If Scenario Simulator executing paired tr.query() evaluations."""

from __future__ import annotations

from app.chatbot.intent_parser import parse_what_if_intent
from app.chatbot.response_generator import generate_bilingual_response
from app.engine.momentum import build_ghost_ribbon
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchProbabilities, MatchStateSnapshot
from app.schemas.whatif_schema import (
    InverseThresholdSolution,
    ScenarioSpec,
    WhatIfQueryRequest,
    WhatIfSimulationResponse,
)


def _solve_inverse_goals(
    engine: TrajectoryEngine,
    scenario: ScenarioSpec,
    current_state: MatchStateSnapshot,
    added_time: int,
) -> tuple[ScenarioSpec, InverseThresholdSolution]:
    """Find minimum additional goals at scenario.target_minute for target_team to reach threshold."""
    team = scenario.target_team or "home"
    threshold = scenario.target_win_prob_threshold or 0.90

    best_prob = 0.0
    for extra_g in range(0, 8):
        hg = current_state.home_goals + (extra_g if team == "home" else 0)
        ag = current_state.away_goals + (extra_g if team == "away" else 0)
        q = engine.query(
            minute=scenario.target_minute,
            home_goals=hg,
            away_goals=ag,
            home_reds=current_state.home_reds,
            away_reds=current_state.away_reds,
            added_time=added_time,
        )
        p_win = q.probabilities.home_win if team == "home" else q.probabilities.away_win
        best_prob = p_win
        if p_win >= threshold:
            updated = scenario.model_copy(
                update={
                    "target_home_goals": hg,
                    "target_away_goals": ag,
                    "baseline_minute": scenario.target_minute,
                    "compare_against_current": False,
                }
            )
            return updated, InverseThresholdSolution(
                achievable=True,
                threshold=threshold,
                team=team,
                required_additional_goals=extra_g,
                achieved_probability=p_win,
            )

    hg_max = current_state.home_goals + (7 if team == "home" else 0)
    ag_max = current_state.away_goals + (7 if team == "away" else 0)
    updated = scenario.model_copy(
        update={
            "target_home_goals": hg_max,
            "target_away_goals": ag_max,
            "baseline_minute": scenario.target_minute,
            "compare_against_current": False,
        }
    )
    return updated, InverseThresholdSolution(
        achievable=False,
        threshold=threshold,
        team=team,
        required_additional_goals=7,
        achieved_probability=best_prob,
    )


def _solve_inverse_minute(
    engine: TrajectoryEngine,
    scenario: ScenarioSpec,
    current_minute: float,
    current_state: MatchStateSnapshot,
    added_time: int,
) -> tuple[ScenarioSpec, InverseThresholdSolution]:
    """Find earliest minute >= current_minute where holding current score crosses win-prob threshold."""
    team = scenario.target_team or "home"
    threshold = scenario.target_win_prob_threshold or 0.85
    full_end = engine.total_minutes + max(0, added_time)

    start_int = int(round(current_minute))
    best_prob = 0.0
    for m in range(start_int, full_end + 1):
        q = engine.query(
            minute=float(m),
            home_goals=current_state.home_goals,
            away_goals=current_state.away_goals,
            home_reds=current_state.home_reds,
            away_reds=current_state.away_reds,
            added_time=added_time,
        )
        p_win = q.probabilities.home_win if team == "home" else q.probabilities.away_win
        best_prob = p_win
        if p_win >= threshold:
            updated = scenario.model_copy(update={"target_minute": float(m)})
            return updated, InverseThresholdSolution(
                achievable=True,
                threshold=threshold,
                team=team,
                required_minute=float(m),
                achieved_probability=p_win,
            )

    updated = scenario.model_copy(update={"target_minute": float(full_end)})
    return updated, InverseThresholdSolution(
        achievable=False,
        threshold=threshold,
        team=team,
        required_minute=None,
        achieved_probability=best_prob,
    )


async def run_what_if_simulation(
    engine: TrajectoryEngine,
    request: WhatIfQueryRequest,
    current_minute: float,
    current_state: MatchStateSnapshot,
    home_team: str = "Chủ nhà",
    away_team: str = "Đội khách",
    home_short: str = "HOM",
    away_short: str = "AWY",
    added_time: int = 3,
) -> WhatIfSimulationResponse:
    """
    Full What-If pipeline:
    1. Parse bilingual natural language or slider overrides -> ScenarioSpec
    2. Solve inverse target problems if requested
    3. Query baseline vs counterfactual states via tr.query()
    4. Compute Delta %, 11x11 Delta Matrix, Ghost Ribbon, Survival %, and VI/EN commentary
    """
    eff_added = request.added_time if request.added_time is not None else added_time

    scenario = await parse_what_if_intent(
        request=request,
        current_minute=current_minute,
        current_state=current_state,
        home_team=home_team,
        away_team=away_team,
        home_short=home_short,
        away_short=away_short,
        total_minutes=engine.total_minutes,
        added_time=eff_added,
    )

    inverse_solution: InverseThresholdSolution | None = None
    if scenario.intent_type == "inverse_goals":
        scenario, inverse_solution = _solve_inverse_goals(
            engine=engine,
            scenario=scenario,
            current_state=current_state,
            added_time=eff_added,
        )
    elif scenario.intent_type == "inverse_minute":
        scenario, inverse_solution = _solve_inverse_minute(
            engine=engine,
            scenario=scenario,
            current_minute=current_minute,
            current_state=current_state,
            added_time=eff_added,
        )

    # Baseline query (at current_minute for hold_score/inverse_minute, or at target_minute for counterfactual event)
    baseline = engine.query(
        minute=scenario.baseline_minute,
        home_goals=current_state.home_goals,
        away_goals=current_state.away_goals,
        home_reds=current_state.home_reds,
        away_reds=current_state.away_reds,
        added_time=eff_added,
    )

    counterfactual_state = MatchStateSnapshot(
        home_goals=scenario.target_home_goals,
        away_goals=scenario.target_away_goals,
        home_reds=scenario.target_home_reds,
        away_reds=scenario.target_away_reds,
    )
    counterfactual = engine.query(
        minute=scenario.target_minute,
        home_goals=counterfactual_state.home_goals,
        away_goals=counterfactual_state.away_goals,
        home_reds=counterfactual_state.home_reds,
        away_reds=counterfactual_state.away_reds,
        added_time=eff_added,
    )

    deltas = MatchProbabilities(
        home_win=round(counterfactual.probabilities.home_win - baseline.probabilities.home_win, 6),
        draw=round(counterfactual.probabilities.draw - baseline.probabilities.draw, 6),
        away_win=round(counterfactual.probabilities.away_win - baseline.probabilities.away_win, 6),
    )

    delta_matrix_11x11 = [
        [
            round(counterfactual.score_matrix_11x11[i][j] - baseline.score_matrix_11x11[i][j], 6)
            for j in range(11)
        ]
        for i in range(11)
    ]

    survival_prob: float | None = None
    if scenario.intent_type in ("hold_score", "inverse_minute") and scenario.target_minute > current_minute:
        survival_prob = engine.hold_score_survival_probability(
            minute_start=current_minute,
            minute_end=scenario.target_minute,
            home_goals=current_state.home_goals,
            away_goals=current_state.away_goals,
            home_reds=current_state.home_reds,
            away_reds=current_state.away_reds,
            added_time=eff_added,
        )

    ghost_ribbon = build_ghost_ribbon(
        engine=engine,
        current_minute=current_minute,
        current_state=current_state,
        target_minute=scenario.target_minute,
        target_state=counterfactual_state,
        added_time=eff_added,
    )

    answer_vi, answer_en = generate_bilingual_response(
        scenario=scenario,
        baseline=baseline,
        counterfactual=counterfactual,
        deltas=deltas,
        home_team=home_team,
        away_team=away_team,
        regular_minutes=engine.total_minutes,
        survival_probability=survival_prob,
        inverse_solution=inverse_solution,
    )

    display_question = (
        request.question.strip()
        if request.question.strip()
        else (scenario.description_vi if request.lang == "vi" else scenario.description_en)
    )

    return WhatIfSimulationResponse(
        question=display_question,
        lang=request.lang,
        scenario=scenario,
        baseline=baseline,
        counterfactual=counterfactual,
        deltas=deltas,
        delta_matrix_11x11=delta_matrix_11x11,
        ghost_ribbon=ghost_ribbon,
        survival_probability=survival_prob,
        inverse_solution=inverse_solution,
        answer_vi=answer_vi,
        answer_en=answer_en,
        answer=answer_vi if request.lang == "vi" else answer_en,
    )

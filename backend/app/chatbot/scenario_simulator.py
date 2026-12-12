"""Counterfactual What-If Scenario Simulator: Single-Event, Inverse Solvers & Multi-Step Causal Chains."""

from __future__ import annotations

from app.chatbot.intent_parser import parse_what_if_intent
from app.chatbot.response_generator import generate_bilingual_response
from app.engine.momentum import build_ghost_ribbon, format_minute_label
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchProbabilities, MatchStateSnapshot, RibbonPoint
from app.schemas.whatif_schema import (
    ChainedStepResult,
    ChainedWhatIfRequest,
    ChainedWhatIfResponse,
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
        [round(counterfactual.score_matrix_11x11[i][j] - baseline.score_matrix_11x11[i][j], 6) for j in range(11)]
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


def run_chained_what_if(
    engine: TrajectoryEngine,
    request: ChainedWhatIfRequest,
    current_minute: float,
    current_state: MatchStateSnapshot,
    home_team: str = "Chủ nhà",
    away_team: str = "Đội khách",
    added_time: int = 3,
) -> ChainedWhatIfResponse:
    """
    Execute a 1..4 step causal What-If sequence producing:
      - Step-by-step Probability Waterfall
      - Joint intermediate hold-interval likelihood
      - Multi-kink Ghost Trajectory Ribbon across every event step to 90'+
      - Final 11x11 counterfactual score matrix & cell-by-cell delta matrix
    """
    eff_added = request.added_time if request.added_time is not None else added_time
    full_end = float(engine.total_minutes + max(0, eff_added))

    ordered_steps = sorted(request.steps, key=lambda s: s.minute)
    baseline = engine.query(
        minute=current_minute,
        home_goals=current_state.home_goals,
        away_goals=current_state.away_goals,
        home_reds=current_state.home_reds,
        away_reds=current_state.away_reds,
        added_time=eff_added,
    )

    running_min = float(current_minute)
    running_state = current_state.model_copy()
    step_results: list[ChainedStepResult] = []
    ghost_ribbon: list[RibbonPoint] = []
    joint_likelihood = 1.0

    def append_segment(m_start: float, m_end: float, st: MatchStateSnapshot) -> None:
        m = m_start
        while m < m_end - 0.1:
            q = engine.query(
                minute=m,
                home_goals=st.home_goals,
                away_goals=st.away_goals,
                home_reds=st.home_reds,
                away_reds=st.away_reds,
                added_time=eff_added,
            )
            ghost_ribbon.append(
                RibbonPoint(
                    minute=round(m, 2),
                    label=format_minute_label(m, engine.total_minutes),
                    home_win=q.probabilities.home_win,
                    draw=q.probabilities.draw,
                    away_win=q.probabilities.away_win,
                    home_goals=st.home_goals,
                    away_goals=st.away_goals,
                    home_reds=st.home_reds,
                    away_reds=st.away_reds,
                )
            )
            m += 2.0

    prev_query = baseline
    for idx, step in enumerate(ordered_steps, start=1):
        step_min = max(running_min, min(full_end, float(step.minute)))
        append_segment(running_min, step_min, running_state)

        interval_surv = engine.hold_score_survival_probability(
            minute_start=running_min,
            minute_end=step_min,
            home_goals=running_state.home_goals,
            away_goals=running_state.away_goals,
            home_reds=running_state.home_reds,
            away_reds=running_state.away_reds,
            added_time=eff_added,
        )
        joint_likelihood *= interval_surv

        # Pre-event point at step_min for crisp vertical jump on Ghost Ribbon
        q_pre = engine.query(
            minute=step_min,
            home_goals=running_state.home_goals,
            away_goals=running_state.away_goals,
            home_reds=running_state.home_reds,
            away_reds=running_state.away_reds,
            added_time=eff_added,
        )
        if step.event_type != "hold":
            ghost_ribbon.append(
                RibbonPoint(
                    minute=round(max(running_min, step_min - 0.01), 2),
                    label=format_minute_label(step_min, engine.total_minutes),
                    home_win=q_pre.probabilities.home_win,
                    draw=q_pre.probabilities.draw,
                    away_win=q_pre.probabilities.away_win,
                    home_goals=running_state.home_goals,
                    away_goals=running_state.away_goals,
                    home_reds=running_state.home_reds,
                    away_reds=running_state.away_reds,
                )
            )

        next_state = running_state.model_copy()
        lbl_vi = ""
        lbl_en = ""
        if step.event_type == "home_goal":
            next_state.home_goals += 1
            lbl_vi = f"⚽ {home_team} ghi bàn"
            lbl_en = f"⚽ {home_team} scores"
        elif step.event_type == "away_goal":
            next_state.away_goals += 1
            lbl_vi = f"⚽ {away_team} ghi bàn"
            lbl_en = f"⚽ {away_team} scores"
        elif step.event_type == "home_red":
            next_state.home_reds = min(5, next_state.home_reds + 1)
            lbl_vi = f"🟥 {home_team} nhận thẻ đỏ"
            lbl_en = f"🟥 {home_team} red card"
        elif step.event_type == "away_red":
            next_state.away_reds = min(5, next_state.away_reds + 1)
            lbl_vi = f"🟥 {away_team} nhận thẻ đỏ"
            lbl_en = f"🟥 {away_team} red card"
        else:
            lbl_vi = f"🛡️ Giữ nguyên tỉ số đến {format_minute_label(step_min, engine.total_minutes)}"
            lbl_en = f"🛡️ Hold score through {format_minute_label(step_min, engine.total_minutes)}"

        q_post = engine.query(
            minute=step_min,
            home_goals=next_state.home_goals,
            away_goals=next_state.away_goals,
            home_reds=next_state.home_reds,
            away_reds=next_state.away_reds,
            added_time=eff_added,
        )
        ghost_ribbon.append(
            RibbonPoint(
                minute=round(step_min, 2),
                label=format_minute_label(step_min, engine.total_minutes),
                home_win=q_post.probabilities.home_win,
                draw=q_post.probabilities.draw,
                away_win=q_post.probabilities.away_win,
                home_goals=next_state.home_goals,
                away_goals=next_state.away_goals,
                home_reds=next_state.home_reds,
                away_reds=next_state.away_reds,
                is_post_event=True,
            )
        )

        ref_before = prev_query if step.event_type == "hold" else q_pre
        step_deltas = MatchProbabilities(
            home_win=round(q_post.probabilities.home_win - ref_before.probabilities.home_win, 6),
            draw=round(q_post.probabilities.draw - ref_before.probabilities.draw, 6),
            away_win=round(q_post.probabilities.away_win - ref_before.probabilities.away_win, 6),
        )

        step_results.append(
            ChainedStepResult(
                step_index=idx,
                minute=round(step_min, 1),
                event_type=step.event_type,
                label_vi=lbl_vi,
                label_en=lbl_en,
                score_after=f"{next_state.home_goals}–{next_state.away_goals}",
                reds_after=f"{next_state.home_reds}–{next_state.away_reds}",
                probabilities_before=ref_before.probabilities,
                probabilities_after=q_post.probabilities,
                step_deltas=step_deltas,
                interval_survival_prob=round(interval_surv, 4),
            )
        )

        running_min = step_min
        running_state = next_state
        prev_query = q_post

    # Project final segment from last step -> full_end
    append_segment(running_min + 2.0, full_end, running_state)
    q_ft = engine.query(
        minute=full_end,
        home_goals=running_state.home_goals,
        away_goals=running_state.away_goals,
        home_reds=running_state.home_reds,
        away_reds=running_state.away_reds,
        added_time=eff_added,
    )
    ghost_ribbon.append(
        RibbonPoint(
            minute=round(full_end, 2),
            label=format_minute_label(full_end, engine.total_minutes),
            home_win=q_ft.probabilities.home_win,
            draw=q_ft.probabilities.draw,
            away_win=q_ft.probabilities.away_win,
            home_goals=running_state.home_goals,
            away_goals=running_state.away_goals,
            home_reds=running_state.home_reds,
            away_reds=running_state.away_reds,
        )
    )

    final_result = prev_query
    cum_deltas = MatchProbabilities(
        home_win=round(final_result.probabilities.home_win - baseline.probabilities.home_win, 6),
        draw=round(final_result.probabilities.draw - baseline.probabilities.draw, 6),
        away_win=round(final_result.probabilities.away_win - baseline.probabilities.away_win, 6),
    )
    delta_matrix = [
        [round(final_result.score_matrix_11x11[i][j] - baseline.score_matrix_11x11[i][j], 6) for j in range(11)]
        for i in range(11)
    ]

    summary_vi = (
        f"Sau chuỗi **{len(step_results)} biến cố** (tỉ số cuối chuỗi **{running_state.home_goals}–{running_state.away_goals}** "
        f"tại **{format_minute_label(running_min, engine.total_minutes)}**): **{home_team}** "
        f"**{baseline.probabilities.home_win * 100:.1f}% → {final_result.probabilities.home_win * 100:.1f}%** "
        f"(**{cum_deltas.home_win * 100:+.1f}%**), **{away_team}** "
        f"**{baseline.probabilities.away_win * 100:.1f}% → {final_result.probabilities.away_win * 100:.1f}%** "
        f"(**{cum_deltas.away_win * 100:+.1f}%**)."
    )
    summary_en = (
        f"After **{len(step_results)} chained events** (reaching **{running_state.home_goals}–{running_state.away_goals}** "
        f"at **{format_minute_label(running_min, engine.total_minutes)}**): **{home_team}** shifts "
        f"**{baseline.probabilities.home_win * 100:.1f}% → {final_result.probabilities.home_win * 100:.1f}%** "
        f"(**{cum_deltas.home_win * 100:+.1f}%**), **{away_team}** shifts "
        f"**{baseline.probabilities.away_win * 100:.1f}% → {final_result.probabilities.away_win * 100:.1f}%** "
        f"(**{cum_deltas.away_win * 100:+.1f}%**)."
    )

    return ChainedWhatIfResponse(
        lang=request.lang,
        baseline=baseline,
        final_result=final_result,
        cumulative_deltas=cum_deltas,
        delta_matrix_11x11=delta_matrix,
        steps=step_results,
        joint_hold_likelihood=round(joint_likelihood, 5),
        ghost_ribbon=ghost_ribbon,
        summary_vi=summary_vi,
        summary_en=summary_en,
    )

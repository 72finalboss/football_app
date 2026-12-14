"""Unit tests for Bilingual (Vietnamese + English) What-If Intent Parser & Scenario Simulator."""

import numpy as np
import pytest

from app.chatbot.scenario_simulator import run_what_if_simulation
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchStateSnapshot
from app.schemas.whatif_schema import WhatIfQueryRequest


@pytest.mark.asyncio
async def test_vietnamese_equalizer_at_minute_65() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    state = MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=0)
    req = WhatIfQueryRequest(
        question="Nếu đội khách gỡ hòa ở phút 65 thì cán cân đảo chiều bao nhiêu %?",
        lang="vi",
    )
    res = await run_what_if_simulation(
        engine=tr,
        request=req,
        current_minute=60.0,
        current_state=state,
        home_team="Arsenal",
        away_team="Liverpool",
    )
    assert res.scenario.intent_type == "equalizer"
    assert res.scenario.target_minute == 65.0
    assert res.counterfactual.state.home_goals == 1
    assert res.counterfactual.state.away_goals == 1
    assert res.deltas.home_win < -0.25
    assert res.deltas.draw > 0.10
    assert res.deltas.away_win > 0.10
    assert "65'" in res.answer_vi
    assert np.array(res.delta_matrix_11x11).sum() == pytest.approx(0.0, abs=1e-4)


@pytest.mark.asyncio
async def test_vietnamese_hold_score_with_survival_probability() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    state = MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=0)
    req = WhatIfQueryRequest(
        question="Nếu giữ nguyên tỉ số 1-0 này đến phút 75 thì xác suất thắng tăng lên bao nhiêu %?",
        lang="vi",
    )
    res = await run_what_if_simulation(
        engine=tr,
        request=req,
        current_minute=58.0,
        current_state=state,
    )
    assert res.scenario.intent_type == "hold_score"
    assert res.scenario.compare_against_current is True
    assert res.scenario.baseline_minute == 58.0
    assert res.scenario.target_minute == 75.0
    assert res.deltas.home_win > 0.05
    assert res.survival_probability is not None
    assert 0.45 < res.survival_probability < 0.85


@pytest.mark.asyncio
async def test_compound_vietnamese_red_card_and_concede_goal() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.50, lambda_away_pre=1.25)
    state = MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=0)
    req = WhatIfQueryRequest(
        question="Giả sử phút 70 đội khách vừa bị thẻ đỏ vừa bị dẫn thêm 1 bàn thì sao?",
        lang="vi",
    )
    res = await run_what_if_simulation(
        engine=tr,
        request=req,
        current_minute=62.0,
        current_state=state,
    )
    assert res.scenario.intent_type == "compound"
    assert res.scenario.target_minute == 70.0
    assert res.counterfactual.state.away_reds == 1
    assert res.counterfactual.state.home_goals == 2
    assert res.counterfactual.state.away_goals == 0
    assert res.counterfactual.probabilities.home_win > 0.92


@pytest.mark.asyncio
async def test_english_queries_and_team_name_matching() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.60, lambda_away_pre=1.30)
    state = MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=0)

    # English red card by team name
    req_rc = WhatIfQueryRequest(
        question="What if Arsenal gets a red card at minute 68?",
        lang="en",
    )
    res_rc = await run_what_if_simulation(
        engine=tr,
        request=req_rc,
        current_minute=60.0,
        current_state=state,
        home_team="Arsenal",
        away_team="Liverpool",
    )
    assert res_rc.scenario.intent_type == "red_card"
    assert res_rc.counterfactual.state.home_reds == 1
    assert res_rc.deltas.home_win < -0.05
    assert "Arsenal" in res_rc.answer_en

    # English relative hold-the-lead
    req_hold = WhatIfQueryRequest(
        question="If we hold the lead for another 15 minutes?",
        lang="en",
    )
    res_hold = await run_what_if_simulation(
        engine=tr,
        request=req_hold,
        current_minute=60.0,
        current_state=state,
        home_team="Arsenal",
        away_team="Liverpool",
    )
    assert res_hold.scenario.intent_type == "hold_score"
    assert res_hold.scenario.target_minute == 75.0
    assert res_hold.deltas.home_win > 0.045


@pytest.mark.asyncio
async def test_inverse_goals_and_inverse_minute_solvers() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    state_tied = MatchStateSnapshot(home_goals=1, away_goals=1, home_reds=0, away_reds=0)

    req_goals = WhatIfQueryRequest(
        question="Cần ghi thêm mấy bàn trước phút 80 để chắc chắn thắng trên 95%?",
        lang="vi",
    )
    res_goals = await run_what_if_simulation(
        engine=tr,
        request=req_goals,
        current_minute=65.0,
        current_state=state_tied,
    )
    assert res_goals.scenario.intent_type == "inverse_goals"
    assert res_goals.inverse_solution is not None
    assert res_goals.inverse_solution.achievable is True
    assert (res_goals.inverse_solution.required_additional_goals or 0) >= 2
    assert res_goals.counterfactual.probabilities.home_win >= 0.95

    state_lead = MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=0)
    req_min = WhatIfQueryRequest(
        question="Until what minute must the home team hold on to exceed 85% win probability?",
        lang="en",
    )
    res_min = await run_what_if_simulation(
        engine=tr,
        request=req_min,
        current_minute=55.0,
        current_state=state_lead,
    )
    assert res_min.scenario.intent_type == "inverse_minute"
    assert res_min.inverse_solution is not None
    assert res_min.inverse_solution.achievable is True
    assert (res_min.inverse_solution.required_minute or 0) > 55.0
    assert res_min.counterfactual.probabilities.home_win >= 0.85


@pytest.mark.asyncio
async def test_interactive_slider_override_mode() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    state = MatchStateSnapshot(home_goals=0, away_goals=0, home_reds=0, away_reds=0)
    req = WhatIfQueryRequest(
        lang="vi",
        override_minute=72.0,
        override_home_goals=2,
        override_away_goals=1,
        override_home_reds=0,
        override_away_reds=1,
    )
    res = await run_what_if_simulation(
        engine=tr,
        request=req,
        current_minute=45.0,
        current_state=state,
    )
    assert res.scenario.parser_source == "slider"
    assert res.counterfactual.state.home_goals == 2
    assert res.counterfactual.state.away_reds == 1
    assert len(res.ghost_ribbon) > 5

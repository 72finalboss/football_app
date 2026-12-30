"""Unit tests for Bilingual (Vietnamese + English) What-If Intent Parser & Scenario Simulator."""

import numpy as np
import pytest

from app.chatbot.intent_parser import ScenarioNotUnderstoodError
from app.chatbot.scenario_simulator import run_what_if_simulation
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchStateSnapshot
from app.schemas.whatif_schema import WhatIfQueryRequest, WhatIfSimulationResponse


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


ARG_FRA = ("Argentina", "France", "ARG", "FRA")


async def _ask(
    question: str, home: int = 0, away: int = 0, teams: tuple[str, str, str, str] = ARG_FRA
) -> WhatIfSimulationResponse:
    return await run_what_if_simulation(
        engine=TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20),
        request=WhatIfQueryRequest(question=question),
        current_minute=60.0,
        current_state=MatchStateSnapshot(home_goals=home, away_goals=away, home_reds=0, away_reds=0),
        home_team=teams[0],
        away_team=teams[1],
        home_short=teams[2],
        away_short=teams[3],
        added_time=4,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "why"),
    [
        ("asdf qwerty", "I didn't understand that"),
        ("Who will win?", "I didn't understand that"),
        ("What if France score at minute 200?", "expected to end at 90+4', so there is no minute 200"),
        ("What if it is 1-0 at 80'?", "It is 2–0, so the score cannot become 1–0"),
        ("What if France win 1-0?", "It is 2–0, so the score cannot become 0–1"),
        ("What if France score 20 goals?", "I didn't understand that"),
        # a formation is no score, and what does not happen is no event
        ("What if France switch to 4-3-3 at minute 70?", "I didn't understand that"),
        ("What if France don’t score?", "I didn't understand that"),
        ("Nếu Argentina không bị thẻ đỏ thì sao?", "I didn't understand that"),
        # something the model does not know is not answered as if only its minute was asked about
        ("Nếu đội khách thay người ở phút 70 thì sao?", "I didn't understand that"),
        # nobody says whose goal or card it is
        ("Nếu Pháp ghi bàn thì sao?", "I didn't understand that"),
        ("What if there is a red card?", "I didn't understand that"),
        ("What if both teams score?", "I didn't understand that"),
        ("What if Messi scores against France?", "I didn't understand that"),
        ("If they score, can France equalize?", "I didn't understand that"),
    ],
)
async def test_a_question_that_is_not_understood_is_not_answered_with_something_else(question: str, why: str) -> None:
    with pytest.raises(ScenarioNotUnderstoodError) as err:
        await _ask(question, home=2)
    assert why in err.value.message_en and err.value.message_vi


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "score"),
    [
        ("What if France win 5-0?", (0, 5)),
        ("What if France beat Argentina 3-2?", (2, 3)),
        ("Nếu Argentina thua 2-3 thì sao?", (2, 3)),
        ("What is France's win probability if it is 3-2 at 80'?", (3, 2)),  # a score is read home first
        ("What if the 0-0 score holds until minute 75?", (0, 0)),
        ("Giữ nguyên tỉ số thêm 10-15 phút nữa thì sao?", (0, 0)),
        ("What if nobody scores until minute 80?", (0, 0)),
        ("What if France score and hold the lead until 80'?", (0, 1)),
        ("What are France's chances if Argentina score?", (1, 0)),
        ("What are France's chances if they score?", (0, 1)),
        ("Nếu Argentina bị France ghi bàn thì sao?", (0, 1)),
        ("What if the hosts beat France 2-0?", (2, 0)),
        ("Nếu tỉ số là 2-1 phút 85 thì sao?", (2, 1)),
        ("Nếu France thắng với tỉ số 2-1 thì sao?", (1, 2)),
        ("Khả năng thắng của France khi tỉ số 2-1?", (2, 1)),
        ("What if it is 2-1 to France?", (1, 2)),
        ("What if France score 2 more goals?", (0, 2)),
        ("What if France score a hat-trick?", (0, 3)),
        ("What if Argentina score and France equalize?", (1, 1)),
    ],
)
async def test_the_score_goes_to_the_team_named(question: str, score: tuple[int, int]) -> None:
    spec = (await _ask(question)).scenario
    assert (spec.target_home_goals, spec.target_away_goals) == score


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "minute"),
    [
        ("What if France score at 80?", 80),
        ("What if France score at 80’?", 80),
        ("What if France score in 5 minutes?", 65),
        ("What if France score with 5 minutes left?", 85),
        ("Nếu France ghi bàn trong 10 phút cuối thì sao?", 80),
        ("Nếu hết trận tỉ số là 1-1 thì sao?", 90),
        ("What if France score at 70' and Argentina equalize at 80'?", 80),
    ],
)
async def test_the_minute_asked_about(question: str, minute: float) -> None:
    assert (await _ask(question)).scenario.target_minute == minute


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("teams", "question", "goals_and_reds"),
    [
        (("Niger", "Nigeria", "NIG", "NGA"), "What if Nigeria score?", (0, 1, 0, 0)),
        (("Borussia Dortmund", "Bayern Munich", "BVB", "MUN"), "What if Bayern score?", (0, 1, 0, 0)),
        (("Bosnia and Herzegovina", "France", "BIH", "FRA"), "What if France beat Bosnia and Herzegovina 2-0?", (0, 2, 0, 0)),
        # codes that are also words: "man", "hai"
        (("Manchester United", "Arsenal", "MAN", "ARS"), "What if Arsenal have a man sent off?", (0, 0, 0, 1)),
        (("Brazil", "Haiti", "BRA", "HAI"), "Nếu Brazil bị hai thẻ đỏ thì sao?", (0, 0, 2, 0)),
        (("Manchester United", "Arsenal", "MAN", "ARS"), "What if MAN score?", (1, 0, 0, 0)),
    ],
)
async def test_the_right_team_is_found(
    teams: tuple[str, str, str, str], question: str, goals_and_reds: tuple[int, int, int, int]
) -> None:
    spec = (await _ask(question, teams=teams)).scenario
    assert (spec.target_home_goals, spec.target_away_goals, spec.target_home_reds, spec.target_away_reds) == goals_and_reds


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

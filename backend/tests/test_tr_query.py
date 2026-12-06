"""Unit tests for TrajectoryEngine tr.query(minute), phi_time, red cards, ribbon, and team strength model."""

import time

import pytest

from app.engine.markov_red_card import ctmc_red_card_transition_matrix, phi_time
from app.engine.momentum import build_ghost_ribbon, build_ribbon_and_markers
from app.engine.strength_model import compute_lambdas_from_team_ratings
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import MatchEvent, MatchStateSnapshot


def test_phi_time_empirical_curve_landmarks() -> None:
    from app.engine.calibration_loader import get_calibrated_params

    shares = get_calibrated_params()["time_intensity_15min_shares"]
    expected_2h_share = sum(shares[3:]) / sum(shares)
    assert phi_time(0.0, 90, 0) == pytest.approx(1.0, abs=1e-9)
    assert phi_time(45.0, 90, 0) == pytest.approx(expected_2h_share, abs=1e-6)
    assert 0.50 <= phi_time(45.0, 90, 0) <= 0.65
    assert phi_time(90.0, 90, 0) == pytest.approx(0.0, abs=1e-9)

    # Strictly monotonically decreasing across minutes 0..94
    values = [phi_time(float(m), 90, 4) for m in range(0, 95)]
    for earlier, later in zip(values, values[1:], strict=False):
        assert earlier > later or later == 0.0


def test_monotonic_win_probability_when_holding_lead() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    win_probs = [
        tr.query(minute=m, home_goals=1, away_goals=0, added_time=3).probabilities.home_win
        for m in (15, 30, 45, 60, 75, 85, 90, 93)
    ]
    for p_prev, p_next in zip(win_probs, win_probs[1:], strict=False):
        assert p_next > p_prev
    assert win_probs[-1] == pytest.approx(1.0, abs=1e-6)


def test_red_card_impact_and_ctmc_transition() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.20)
    even = tr.query(minute=55.0, home_goals=1, away_goals=0, home_reds=0, away_reds=0)
    home_red = tr.query(minute=55.0, home_goals=1, away_goals=0, home_reds=1, away_reds=0)
    away_red = tr.query(minute=55.0, home_goals=1, away_goals=0, home_reds=0, away_reds=1)

    assert home_red.probabilities.home_win < even.probabilities.home_win
    assert home_red.probabilities.away_win > even.probabilities.away_win
    assert away_red.probabilities.home_win > even.probabilities.home_win

    p_mat = ctmc_red_card_transition_matrix(30.0)
    assert p_mat.shape == (4, 4)
    for row in p_mat:
        assert row.sum() == pytest.approx(1.0, abs=1e-9)


def test_event_inference_and_ribbon_generation() -> None:
    events = [
        MatchEvent(id="e1", minute=28, type="goal", team="home", player="Saka"),
        MatchEvent(id="e2", minute=60, type="red_card", team="home", player="Saliba"),
        MatchEvent(id="e3", minute=74, type="goal", team="away", player="Salah"),
    ]
    tr = TrajectoryEngine(lambda_home_pre=1.60, lambda_away_pre=1.35, events=events)

    q_30 = tr.query(30.0)
    assert q_30.state.home_goals == 1 and q_30.state.away_goals == 0 and q_30.state.home_reds == 0

    q_62 = tr.query(62.0)
    assert q_62.state.home_reds == 1

    q_80 = tr.query(80.0)
    assert q_80.state.home_goals == 1 and q_80.state.away_goals == 1

    ribbon, markers = build_ribbon_and_markers(
        engine=tr,
        current_minute=80.0,
        home_team="Arsenal",
        away_team="Liverpool",
        added_time=4,
    )
    assert len(markers) == 3
    assert markers[0].home_win_swing > 0.15
    assert markers[1].home_win_swing < -0.05
    assert markers[2].away_win_swing > 0.10
    assert len(ribbon) > 80

    ghost = build_ghost_ribbon(
        engine=tr,
        current_minute=60.0,
        current_state=MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=1, away_reds=0),
        target_minute=75.0,
        target_state=MatchStateSnapshot(home_goals=1, away_goals=1, home_reds=1, away_reds=0),
        added_time=4,
    )
    assert len(ghost) >= 15
    assert ghost[-1].minute == 94.0


def test_team_strength_rating_model_and_query_speed() -> None:
    converted = compute_lambdas_from_team_ratings(
        home_attack=86,
        home_defense=82,
        away_attack=74,
        away_defense=72,
    )
    assert converted.lambda_home_pre > converted.lambda_away_pre
    probs = converted.kickoff_probabilities
    assert probs.home_win + probs.draw + probs.away_win == pytest.approx(1.0, abs=1e-4)
    assert probs.home_win > probs.away_win

    # Benchmark: average tr.query() must execute well under 2ms
    tr = TrajectoryEngine(
        lambda_home_pre=converted.lambda_home_pre,
        lambda_away_pre=converted.lambda_away_pre,
    )
    start = time.perf_counter()
    iterations = 200
    for k in range(iterations):
        tr.query(minute=float(k % 90), home_goals=1, away_goals=0, added_time=3)
    avg_ms = ((time.perf_counter() - start) * 1000.0) / iterations
    assert avg_ms < 2.0, f"Expected <2.0ms per query, got {avg_ms:.3f}ms"

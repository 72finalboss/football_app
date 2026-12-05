"""Unit tests for Quantitative Engine v2: Bayesian Live-Stats, Derived Markets, Knockout, and WPA."""

import pytest

from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    compute_bayesian_lambda_multipliers,
)
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.markets_engine import build_match_markets, compute_ev_and_kelly
from app.engine.momentum import build_ribbon_and_markers
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import ShotEvent
from app.schemas.match_schema import KnockoutConfig, LiveTacticalStats, MatchEvent


def test_bayesian_live_stats_directional_and_bounded() -> None:
    # Home massively dominating on xG, shots on target, and possession at minute 55
    dominant_home = LiveTacticalStats(
        home_xg=2.35,
        away_xg=0.20,
        home_shots=18,
        away_shots=2,
        home_sot=9,
        away_sot=1,
        home_big_chances=4,
        away_big_chances=0,
        home_possession=68.0,
        away_possession=32.0,
        home_dangerous_attacks=72,
        away_dangerous_attacks=18,
    )
    mh, ma, w = compute_bayesian_lambda_multipliers(1.50, 1.30, 55.0, dominant_home)
    assert 0.65 <= mh <= 1.50
    assert 0.65 <= ma <= 1.50
    assert mh > 1.15
    assert ma < 0.90
    assert 0.30 < w < 0.75

    # Compare TrajectoryEngine with vs without live Bayesian stats at 0-0 minute 55
    tr_static = TrajectoryEngine(lambda_home_pre=1.50, lambda_away_pre=1.30)
    tr_bayes = TrajectoryEngine(lambda_home_pre=1.50, lambda_away_pre=1.30, live_stats=dominant_home)
    q_static = tr_static.query(55.0, 0, 0, 0, 0)
    q_bayes = tr_bayes.query(55.0, 0, 0, 0, 0)
    assert q_bayes.probabilities.home_win > q_static.probabilities.home_win + 0.08
    assert q_bayes.bayesian_multiplier_home == mh
    assert q_bayes.bayesian_multiplier_away == ma


def test_derived_markets_invariants_asian_handicap_and_kelly() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.65, lambda_away_pre=1.35)
    q = tr.query(minute=40.0, home_goals=1, away_goals=0, added_time=4)
    markets = build_match_markets(
        match_id="test-m",
        engine=tr,
        query_result=q,
        home_team="Arsenal",
        away_team="Liverpool",
    )

    # Over + Under == 1.0 for every line present
    totals_map = {m.market_key: m.probability for m in markets.totals_markets}
    for key_suffix in ("1_5", "2_5", "3_5", "4_5"):
        assert totals_map[f"over_{key_suffix}"] + totals_map[f"under_{key_suffix}"] == pytest.approx(1.0, abs=1e-4)

    # BTTS Yes + No == 1.0
    btts_map = {m.market_key: m.probability for m in markets.btts_and_clean_sheet}
    assert btts_map["btts_yes"] + btts_map["btts_no"] == pytest.approx(1.0, abs=1e-4)

    # Next goal probabilities sum to 1.0 and 5' <= 10' <= 15'
    gt = markets.goal_timing
    assert gt.next_goal_home + gt.next_goal_away + gt.no_more_goals == pytest.approx(1.0, abs=1e-4)
    assert 0.0 < gt.next_5m < gt.next_10m < gt.next_15m < 1.0

    # Asian Handicap (including quarter-ball split lines like -0.75, -0.25)
    for ah in markets.asian_handicaps:
        assert ah.home_win_prob + ah.push_prob + ah.away_win_prob == pytest.approx(1.0, abs=1e-4)
    quarter_lines = [ah for ah in markets.asian_handicaps if abs((abs(ah.line) * 4) % 2 - 1) < 1e-6]
    assert len(quarter_lines) >= 4

    # +EV and Kelly math check
    ev, kelly = compute_ev_and_kelly(true_prob=0.55, bookie_odds=2.10, kelly_fraction=0.25)
    assert ev == pytest.approx(15.5, abs=0.1)
    assert kelly > 2.5


def test_knockout_two_leg_extra_time_and_penalties() -> None:
    # 1st leg finished 3-3; 2nd leg currently 1-1 at minute 75 (Agg 4-4 -> high Extra Time probability!)
    tr = TrajectoryEngine(lambda_home_pre=1.60, lambda_away_pre=1.45)
    q = tr.query(minute=75.0, home_goals=1, away_goals=1, added_time=4)
    ko_cfg = KnockoutConfig(
        enabled=True,
        is_two_leg=True,
        first_leg_home_goals=3,
        first_leg_away_goals=3,
        home_penalty_skill=0.52,
    )
    res = evaluate_knockout_qualification(q, 1.60, 1.45, ko_cfg)
    assert res.enabled is True
    assert res.aggregate_home == 4 and res.aggregate_away == 4
    assert res.home_qualify_prob + res.away_qualify_prob == pytest.approx(1.0, abs=1e-5)
    assert res.extra_time_prob > 0.45
    assert 0.15 < res.penalties_prob < res.extra_time_prob
    assert (res.home_qualify_90 + res.home_qualify_et + res.home_qualify_pens) == pytest.approx(
        res.home_qualify_prob, abs=1e-4
    )


def test_wpa_leaderboard_and_attack_momentum_wave() -> None:
    events = [
        MatchEvent(id="g1", minute=24, type="goal", team="home", player="Bellingham"),
        MatchEvent(id="r1", minute=58, type="red_card", team="away", player="Walker"),
    ]
    shots = [
        ShotEvent(id="s1", minute=24, team="home", player="Bellingham", x=89, y=48, xg=0.38, outcome="goal"),
        ShotEvent(id="s2", minute=41, team="away", player="Haaland", x=12, y=52, xg=0.41, outcome="saved"),
    ]
    tr = TrajectoryEngine(lambda_home_pre=1.60, lambda_away_pre=1.40, events=events)
    _, markers = build_ribbon_and_markers(tr, 65.0, "Real Madrid", "Man City", added_time=4)
    board, mvp = compute_player_wpa_leaderboard(markers, shots)

    assert len(board) >= 3
    assert mvp is not None
    assert mvp.player == "Bellingham"
    assert mvp.total_wpa > 0.15
    walker = next(e for e in board if e.player == "Walker")
    assert walker.total_wpa < -0.05

    wave = build_attack_momentum_wave(
        65.0,
        shots,
        events,
        LiveTacticalStats(home_possession=56.0, away_possession=44.0),
        home_team_seed="Real Madrid",
    )
    assert len(wave) == 65
    assert all(-100.0 <= b.pressure <= 100.0 for b in wave)

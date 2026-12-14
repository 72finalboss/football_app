"""Unit tests for Coach's Tactical Decision Lab, Broadcast Caster Desk, Bayesian Stats, Pitch Zones & Knockout."""

import numpy as np
import pytest

from app.engine.bayesian_live_stats import compute_bayesian_lambda_multipliers
from app.engine.broadcast_caster import build_caster_desk, compute_next_goal_swing
from app.engine.fitted_params import get_fitted_params
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.momentum import build_ribbon_and_markers
from app.engine.tactical_coach import (
    compute_goal_timing_threat,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import ShotEvent
from app.schemas.match_schema import KnockoutConfig, LiveTacticalStats, MatchEvent


def test_coach_decision_lab_leading_vs_trailing_postures() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    fitted = get_fitted_params().formation_postures

    # Leading 1-0 late at 78': only fitted postures are offered, and the most defensively solid one
    # (lowest fitted defense_mult) carries the lowest next-10' conceding risk
    q_lead = tr.query(minute=78.0, home_goals=1, away_goals=0, added_time=4)
    lab_lead = evaluate_coach_decision_lab("m1", tr, q_lead, "Arsenal", "Liverpool", focus_side="home")
    assert {p.posture for p in lab_lead.postures} == set(fitted)
    safest = min(fitted, key=lambda k: fitted[k].defense_mult)
    by_risk = min(lab_lead.postures, key=lambda p: p.concede_10m_prob)
    assert by_risk.posture == safest
    assert lab_lead.substitutions == [] and lab_lead.player_swaps == []  # no line-up known -> no invented swaps
    assert len(lab_lead.pivot_curve) >= 2

    # With a real line-up, swaps are offered for the players actually on the pitch / on the bench
    from app.engine.player_profiles import default_profile_fields
    from app.schemas.match_schema import PlayerProfile

    def player(pid: str, pos: str, on: bool, xg: float) -> PlayerProfile:
        return PlayerProfile(
            player_id=pid, name=pid, team="home", position=pos, is_starter=on, is_on_pitch=on,
            minutes_played=78.0 if on else 0.0, **{**default_profile_fields(pos), "xg_per90": xg},
        )

    roster = [player("st9", "FW", True, 0.30), player("cm8", "MF", True, 0.10), player("sub19", "FW", False, 0.45)]
    lab_roster = evaluate_coach_decision_lab("m1", tr, q_lead, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert lab_roster.player_swaps and {s.sub_in.player_id for s in lab_roster.player_swaps} == {"sub19"}

    # Trailing 0-1 late at 78': the most attacking fitted posture gives the best chance of a comeback win
    q_trail = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    lab_trail = evaluate_coach_decision_lab("m1", tr, q_trail, "Arsenal", "Liverpool", focus_side="home")
    boldest = max(fitted, key=lambda k: fitted[k].attack_mult)
    assert max(lab_trail.postures, key=lambda p: p.win_prob).posture == boldest


def test_bayesian_monotonicity_zones_finishing_and_goal_threat() -> None:
    low_stats = LiveTacticalStats(home_xg=0.35, away_xg=1.60, home_sot=1, away_sot=6, home_possession=38, away_possession=62)
    high_stats = LiveTacticalStats(home_xg=2.45, away_xg=0.45, home_sot=7, away_sot=1, home_possession=66, away_possession=34)

    mh_low, ma_low, w_low = compute_bayesian_lambda_multipliers(1.5, 1.3, 60.0, low_stats)
    mh_high, ma_high, w_high = compute_bayesian_lambda_multipliers(1.5, 1.3, 60.0, high_stats)
    assert mh_high > mh_low
    assert ma_high < ma_low
    assert w_low == pytest.approx(w_high, abs=1e-6)

    shots = [
        ShotEvent(id="s1", minute=18, team="home", player="Saka", x=91, y=50, xg=0.42, outcome="goal"),
        ShotEvent(id="s2", minute=34, team="home", player="Martinelli", x=88, y=24, xg=0.22, outcome="saved"),
        ShotEvent(id="s3", minute=50, team="away", player="Salah", x=24, y=52, xg=0.08, outcome="off_target"),
    ]
    tr = TrajectoryEngine(lambda_home_pre=1.62, lambda_away_pre=1.38, live_stats=high_stats)
    q = tr.query(minute=60.0, home_goals=1, away_goals=0, added_time=4)
    threat = compute_goal_timing_threat(tr, q)
    assert 0.0 < threat.next_5m < threat.next_10m < threat.next_15m < 1.0
    assert threat.next_goal_home + threat.next_goal_away + threat.no_more_goals == pytest.approx(1.0, abs=1e-3)

    zones, h_fin, a_fin = compute_zone_and_finishing_diagnostics(shots, high_stats, q.state)
    assert len(zones) == 4
    central = next(z for z in zones if z.zone == "central_box")
    assert central.home_shots == 1 and central.home_xg == pytest.approx(0.42)
    assert h_fin.finishing_delta == pytest.approx(1 - 2.45, abs=0.02)
    assert a_fin.goals == 0


def test_knockout_in_stoppage_time_of_a_90_minute_match_still_plays_extra_time() -> None:
    # Regression: minute 92 with 4 added minutes used to count as "already in extra time" and send a tie to penalties
    tr = TrajectoryEngine(lambda_home_pre=1.4, lambda_away_pre=1.1)
    q = tr.query(minute=92.0, home_goals=1, away_goals=1, added_time=4)
    assert q.total_minutes == 90 and q.phi_time > 0.0
    ko = evaluate_knockout_qualification(q, 1.4, 1.1, KnockoutConfig(enabled=True), total_minutes=q.total_minutes)
    tie = float(np.trace(np.array(q.score_matrix_11x11)))
    assert ko.extra_time_prob == pytest.approx(tie, abs=1e-6)
    assert ko.home_qualify_et > 0.0 and ko.away_qualify_et > 0.0
    assert ko.penalties_prob < tie - 0.05


def test_knockout_on_a_120_minute_trajectory_adds_no_second_extra_time() -> None:
    # Regression: before minute 90 a 120-minute trajectory (which already covers extra time) got another 30 minutes
    tr = TrajectoryEngine(lambda_home_pre=1.4, lambda_away_pre=1.1, total_minutes=120)
    q = tr.query(minute=60.0, home_goals=0, away_goals=0)
    assert q.total_minutes == 120
    ko = evaluate_knockout_qualification(q, 1.4, 1.1, KnockoutConfig(enabled=True), total_minutes=q.total_minutes)
    tie = float(np.trace(np.array(q.score_matrix_11x11)))
    assert ko.extra_time_prob == 0.0 and ko.home_qualify_et == 0.0 and ko.away_qualify_et == 0.0
    assert ko.penalties_prob == pytest.approx(tie, abs=1e-6)


def test_knockout_two_leg_and_broadcast_caster_desk() -> None:
    events = [
        MatchEvent(id="e1", minute=12, type="goal", team="away", player="Rodrygo"),
        MatchEvent(id="e2", minute=68, type="goal", team="home", player="Kevin De Bruyne"),
    ]
    shots = [
        ShotEvent(id="k1", minute=12, team="away", player="Rodrygo", x=9, y=54, xg=0.46, outcome="goal"),
        ShotEvent(id="k2", minute=68, team="home", player="Kevin De Bruyne", x=91, y=46, xg=0.44, outcome="goal"),
    ]
    stats = LiveTacticalStats(home_xg=1.95, away_xg=0.62, home_shots=7, away_shots=2, home_sot=4, away_sot=2)
    ko_cfg = KnockoutConfig(enabled=True, is_two_leg=True, first_leg_home_goals=3, first_leg_away_goals=3)
    tr = TrajectoryEngine(lambda_home_pre=1.74, lambda_away_pre=1.28, events=events, live_stats=stats)
    q = tr.query(minute=72.0, home_goals=1, away_goals=1, added_time=5)

    ko = evaluate_knockout_qualification(q, 1.74, 1.28, ko_cfg)
    assert ko.home_qualify_prob + ko.away_qualify_prob == pytest.approx(1.0, abs=1e-4)
    assert ko.extra_time_prob > 0.25
    assert ko.penalties_prob > 0.05

    _, markers = build_ribbon_and_markers(tr, 72.0, "Man City", "Real Madrid", added_time=5)
    board, mvp = compute_player_wpa_leaderboard(markers, shots)
    assert mvp is not None and len(board) >= 2

    swing = compute_next_goal_swing(tr, q, "Man City", "Real Madrid", ko_cfg)
    assert swing.home_goal_swing_pct > 20.0
    assert swing.home_qualify_if_home_scores is not None and swing.home_qualify_if_away_scores is not None
    assert swing.home_qualify_if_home_scores > swing.home_qualify_if_away_scores

    zones, h_fin, a_fin = compute_zone_and_finishing_diagnostics(shots, stats, q.state)
    threat = compute_goal_timing_threat(tr, q)
    lab = evaluate_coach_decision_lab("ko", tr, q, "Man City", "Real Madrid", "home", ko_cfg)
    from app.engine.bayesian_live_stats import summarize_bayesian_adjustment

    bayes = summarize_bayesian_adjustment(1.74, 1.28, 72.0, stats, "Man City", "Real Madrid", 90, 5)
    desk = build_caster_desk(
        match_id="ko",
        home_team="Man City",
        away_team="Real Madrid",
        home_short="MCI",
        away_short="RMA",
        engine=tr,
        query_result=q,
        live_stats=stats,
        bayesian=bayes,
        markers=markers,
        pitch_zones=zones,
        home_finishing=h_fin,
        away_finishing=a_fin,
        mvp=mvp,
        knockout=ko,
        knockout_config=ko_cfg,
        goal_threat=threat,
        coach_lab=lab,
    )
    assert len(desk.talking_points) >= 5
    assert "Man City" in desk.briefing_markdown_en
    assert "Man City" in desk.briefing_markdown_vi
    # Strict zero-betting check on generated copy
    joined = (desk.briefing_markdown_en + desk.briefing_markdown_vi).lower()
    for banned in ("kelly", "bookmaker", "+ev", "paper trade", "handicap"):
        assert banned not in joined

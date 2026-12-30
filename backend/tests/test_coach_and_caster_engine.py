"""Unit tests for Coach's Tactical Decision Lab, Broadcast Caster Desk, Bayesian Stats, Pitch Zones & Knockout."""

import numpy as np
import pytest

from app.engine.bayesian_live_stats import (
    compute_bayesian_lambda_multipliers,
    summarize_bayesian_adjustment,
    xg_known,
)
from app.engine.broadcast_caster import build_caster_desk, compute_next_goal_swing
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.momentum import build_ribbon_and_markers, event_minute_label
from app.engine.player_profiles import default_profile_fields
from app.engine.tactical_coach import (
    compute_goal_timing_threat,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
    simulate_single_player_swap,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import BroadcastCasterDeskResponse, ShotEvent
from app.schemas.match_schema import KnockoutConfig, LiveTacticalStats, MatchEvent, MatchStateSnapshot, PlayerProfile


def _player(pid: str, pos: str, on: bool, xg: float) -> PlayerProfile:
    return PlayerProfile(
        player_id=pid, name=pid, team="home", position=pos, is_starter=on, is_on_pitch=on,
        minutes_played=78.0 if on else 0.0, **{**default_profile_fields(pos), "xg_per90": xg},
    )


def test_coach_decision_lab_offers_real_swaps_only() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    q_lead = tr.query(minute=78.0, home_goals=1, away_goals=0, added_time=4)

    # No line-up known: no invented swaps, and the call says why (formation postures were dropped: their fitted
    # effects were within noise of a balanced shape)
    lab = evaluate_coach_decision_lab("m1", tr, q_lead, "Arsenal", "Liverpool", focus_side="home")
    assert lab.substitutions == [] and lab.player_swaps == []
    assert lab.headline_call_en == "No line-up from the feed for Arsenal: no substitution to weigh."
    assert not {"postures", "pivot_curve", "recommended_posture"} & set(type(lab).model_fields)

    # With a real line-up, swaps are offered for the players actually on the pitch / on the bench
    roster = [_player("st9", "FW", True, 0.30), _player("cm8", "MF", True, 0.10), _player("sub19", "FW", False, 0.45)]
    lab_roster = evaluate_coach_decision_lab("m1", tr, q_lead, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert lab_roster.player_swaps and {s.sub_in.player_id for s in lab_roster.player_swaps} == {"sub19"}

    # Trailing 0-1 late: a sharper striker for the weakest outfield player raises the win chance, and the call names it
    q_trail = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    lab_trail = evaluate_coach_decision_lab("m1", tr, q_trail, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    top = lab_trail.player_swaps[0]
    assert top.win_delta > 0 and top.win_delta == max(s.win_delta for s in lab_trail.player_swaps)
    assert lab_trail.headline_call_en.startswith(f"Coach call for Arsenal: {top.sub_in.name} for {top.starter_out.name} → ")
    assert lab_trail.headline_call_en.endswith(f"% win ({top.win_delta * 100:+.1f}%).")


def test_players_who_have_gone_off_are_not_offered_again() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    q = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    gone_starter = _player("st11", "FW", True, 0.90).model_copy(update={"is_on_pitch": False, "minutes_played": 64.0})
    gone_sub = _player("sub20", "FW", False, 0.80).model_copy(update={"minutes_played": 10.0})
    roster = [_player("st9", "FW", True, 0.30), gone_starter, gone_sub, _player("sub19", "FW", False, 0.45)]
    lab = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert [p.player_id for p in lab.bench_roster] == ["sub19"]
    assert {s.sub_in.player_id for s in lab.player_swaps} == {"sub19"}

    used_up = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster[:3])
    assert used_up.player_swaps == [] and used_up.bench_roster == []
    assert used_up.headline_call_en == "The line-up lists no unused substitute for Arsenal: no substitution to weigh."


@pytest.mark.parametrize(("minute", "total", "limit"), [(78.0, 90, 5), (93.0, 90, 5), (89.0, 120, 5), (100.0, 120, 6)])
def test_no_swap_is_offered_once_the_substitutions_are_used(minute: float, total: int, limit: int) -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40, total_minutes=total)
    q = tr.query(minute=minute, home_goals=0, away_goals=1, added_time=4)
    came_on = [_player(f"on{i}", "MF", False, 0.1).model_copy(update={"is_on_pitch": True}) for i in range(limit)]
    roster = [_player("st9", "FW", True, 0.30), *came_on[1:], _player("sub19", "FW", False, 0.45)]
    before = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert [p.player_id for p in before.bench_roster] == ["sub19"] and before.player_swaps
    after = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=[came_on[0], *roster])
    assert after.bench_roster == [] and after.player_swaps == []
    assert after.headline_call_en == f"Arsenal have used all {limit} substitutions."


def test_a_substitute_whose_position_is_not_known_is_never_suggested() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    q = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    unknown = _player("keeper?", "MF", False, 0.90).model_copy(update={"position_known": False})
    roster = [_player("st9", "FW", True, 0.30), unknown, _player("sub19", "FW", False, 0.45)]
    lab = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert {s.sub_in.player_id for s in lab.player_swaps} == {"sub19"}
    assert unknown in lab.bench_roster  # still there to be picked by hand, without a claimed position
    by_hand = simulate_single_player_swap(tr, q, "home", roster[0], unknown, KnockoutConfig(), full_roster=roster)
    assert "On keeper? (?, " in by_hand.rationale_en

    alone = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster[:2])
    assert alone.player_swaps == [] and alone.bench_roster == [unknown]
    assert "does not say where Arsenal's substitutes play" in alone.headline_call_en


@pytest.mark.parametrize(
    ("event_id", "minute", "label"),
    [("sb-3869685-g-771", 22.4, "23'"), ("sb-3942226-g-1868", 51.0, "51'"), ("sb-1-g-1", 90.2, "90+1'"), ("espn-1", 23.0, "23'"),
     ("ev-ab12cd", 22.4, "22'")],
)
def test_a_statsbomb_goal_is_labelled_with_the_minute_being_played(event_id: str, minute: float, label: str) -> None:
    assert event_minute_label(event_id, minute) == label


def test_the_coach_call_says_when_no_swap_helps() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    q = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    roster = [_player("st9", "FW", True, 0.60), _player("dm6", "DF", False, 0.01)]  # only a weaker player to bring on
    lab = evaluate_coach_decision_lab("m1", tr, q, "Arsenal", "Liverpool", focus_side="home", roster=roster)
    assert lab.player_swaps and lab.player_swaps[0].win_delta <= 0
    assert lab.headline_call_en == "Coach call for Arsenal: no substitution raises the win chance."


def test_the_coach_call_in_a_knockout_tie_is_about_qualifying() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.55, lambda_away_pre=1.40)
    q = tr.query(minute=78.0, home_goals=0, away_goals=1, added_time=4)
    roster = [_player("st9", "FW", True, 0.30), _player("cm8", "MF", True, 0.10), _player("sub19", "FW", False, 0.45)]
    lab = evaluate_coach_decision_lab(
        "m1", tr, q, "Arsenal", "Liverpool", focus_side="home", knockout_config=KnockoutConfig(enabled=True), roster=roster
    )
    top = lab.player_swaps[0]
    assert top.qualify_delta is not None and top.qualify_delta > 0
    assert lab.baseline_qualify_prob is not None
    qual = (lab.baseline_qualify_prob + top.qualify_delta) * 100
    assert abs(float(lab.headline_call_en.split("→ ")[1].split("%")[0]) - qual) < 0.06
    assert lab.headline_call_en.endswith(f"% to qualify ({top.qualify_delta * 100:+.1f}%).")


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
    bayes = summarize_bayesian_adjustment(1.74, 1.28, 72.0, stats, "Man City", "Real Madrid", 90, 5)
    desk_input = dict(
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
    desk = build_caster_desk(**desk_input)
    assert len(desk.talking_points) >= 5
    assert "Man City" in desk.briefing_markdown_en
    assert "Man City" in desk.briefing_markdown_vi
    # Strict zero-betting check on generated copy
    joined = (desk.briefing_markdown_en + desk.briefing_markdown_vi).lower()
    for banned in ("kelly", "bookmaker", "+ev", "paper trade", "handicap"):
        assert banned not in joined
    assert "1.95 xG" in desk.briefing_markdown_en and "1.95 xG" in desk.briefing_markdown_vi

    # A feed that counts shots but sends no xG (ESPN): the desk says so instead of "0.00 xG from 7 shots"
    no_xg = build_caster_desk(**{**desk_input, "live_stats": stats.model_copy(update={"home_xg": 0.0, "away_xg": 0.0})})
    assert "tp-finishing" in {p.id for p in desk.talking_points} - {p.id for p in no_xg.talking_points}
    assert " xG`" not in no_xg.model_dump_json() and "0.00 xG" not in no_xg.model_dump_json()
    assert "this feed has no xG" in no_xg.briefing_markdown_en

    def point(d: BroadcastCasterDeskResponse, point_id: str) -> str:
        return " ".join(p.script_vi + p.script_en for p in d.talking_points if p.id == point_id)

    assert "primary shot threat" in point(desk, "tp-coach-call") and "shots" in point(desk, "tp-mvp")
    assert "tp-next-goal" in {p.id for p in desk.talking_points} and "Next-Goal Leverage" in desk.briefing_markdown_en

    # A feed that lists no single shots (ESPN): no threat zone and no "0 shots" for a scorer
    no_zones, h_none, a_none = compute_zone_and_finishing_diagnostics([], stats, q.state)
    _, scorer = compute_player_wpa_leaderboard(markers, [])
    unlisted = build_caster_desk(
        **{**desk_input, "pitch_zones": no_zones, "home_finishing": h_none, "away_finishing": a_none, "mvp": scorer}
    )
    assert "threat" not in point(unlisted, "tp-coach-call") and "no shots yet" not in unlisted.model_dump_json().lower()
    assert "G)" in point(unlisted, "tp-mvp") and "shots" not in point(unlisted, "tp-mvp")
    assert "Man City → no shot positions | Real Madrid → no shot positions" in unlisted.briefing_markdown_en

    # Minutes read as on the scoreboard: 61' (never "61th"), and 90+3' in stoppage time
    assert "At 72', with the tie at 4–4, Man City hold a " in point(desk, "tp-knockout")
    late_events = [*events, MatchEvent(id="e3", minute=90, added_minute=2, type="goal", team="home", player="Phil Foden")]
    late_tr = TrajectoryEngine(lambda_home_pre=1.74, lambda_away_pre=1.28, events=late_events, live_stats=stats)
    late_q = late_tr.query(minute=93.0, home_goals=2, away_goals=1, added_time=5)
    _, late_markers = build_ribbon_and_markers(late_tr, 93.0, "Man City", "Real Madrid", added_time=5)
    late = build_caster_desk(**{**desk_input, "engine": late_tr, "query_result": late_q, "markers": late_markers[-1:]})
    assert "93'" not in late.model_dump_json() and "(90+3')" in late.briefing_markdown_en
    assert "Phil Foden's 90+2' goal" in point(late, "tp-turning-point")

    # The turning point is the larger change of either side's chance, not of the home side's only
    small = markers[0].model_copy(update={"home_win_swing": 0.10, "away_win_swing": -0.05})
    large = markers[-1].model_copy(update={"home_win_swing": -0.02, "away_win_swing": 0.30})
    swung = build_caster_desk(**{**desk_input, "markers": [small, large]})
    turning = next(p for p in swung.talking_points if p.id == "tp-turning-point")
    assert turning.metric_highlight == "Δ 30.0%" and large.event.player in turning.headline_en

    # After the final whistle: nothing about a next goal or the pressure right now
    over = build_caster_desk(**desk_input, finished=True)
    assert {p.id for p in desk.talking_points} - {p.id for p in over.talking_points} == {"tp-next-goal", "tp-momentum"}
    for gone in ("Next-Goal Leverage", "Next-10' Goal Threat", "Bayesian Tempo Read"):
        assert gone in desk.briefing_markdown_en and gone not in over.briefing_markdown_en
    assert len(over.briefing_markdown_vi.splitlines()) == len(over.briefing_markdown_en.splitlines())


def test_tempo_line_only_claims_what_the_feed_and_the_numbers_show() -> None:
    """No "live xG" when the feed only counts shots, and nobody "outperforms" with a rate below the pre-match one."""

    def line(minute: float = 60.0, **stats: float) -> str:
        s = summarize_bayesian_adjustment(1.5, 1.2, minute, LiveTacticalStats(**stats), "Home", "Away")
        assert ("xG" in s.signal_summary_vi) == ("xG" in s.signal_summary_en)
        return s.signal_summary_en

    assert "outperforming" in line(home_xg=2.0, away_xg=0.1) and "live xG" in line(home_xg=2.0, away_xg=0.1)
    shots_only = line(home_shots=20, home_sot=9, away_shots=1)
    assert "outperforming" in shots_only and "xG" not in shots_only
    for quiet in (line(85.0, home_xg=0.1, away_xg=0.02), line(85.0, home_xg=0.02, away_xg=0.1)):
        assert "Home -" in quiet and "Away -" in quiet
        assert "outperforming" not in quiet and "superior" not in quiet


@pytest.mark.parametrize(
    ("stats", "goals", "known"),
    [
        ({}, 0, True),  # nothing has happened yet: 0.00 is right
        ({"home_shots": 3}, 0, False),
        ({}, 1, False),  # a feed with the score only
        ({"home_shots": 3, "away_xg": 0.1}, 0, True),
    ],
)
def test_zero_xg_counts_as_unknown_once_there_are_shots_or_goals(stats: dict, goals: int, known: bool) -> None:
    assert xg_known(LiveTacticalStats(**stats), MatchStateSnapshot(home_goals=goals)) is known

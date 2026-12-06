"""Coach's Tactical Lab v3: Calibrated Formation Postures, Real Starter->Sub Roster Swaps & Pitch Zone Diagnostics."""

from __future__ import annotations

import math

from app.engine.calibration_loader import get_calibrated_params
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.markov_red_card import phi_time
from app.engine.poisson_dixon_coles import remaining_goals_distribution
from app.engine.score_matrix import aggregate_match_probabilities, build_score_matrix_11x11
from app.engine.trajectory import TrajectoryEngine
from app.schemas.analytics_schema import (
    CoachDecisionLabResponse,
    GoalThreatOutlook,
    PitchZoneKey,
    PitchZoneMetric,
    PivotMinutePoint,
    PlayerSwapRecommendation,
    PostureKey,
    ShotEvent,
    SubstitutionImpactOption,
    TacticalPostureOption,
    TeamFinishingDiagnostic,
)
from app.schemas.match_schema import (
    KnockoutConfig,
    LiveTacticalStats,
    MatchProbabilities,
    MatchStateSnapshot,
    PlayerProfile,
    RemainingXG,
    TeamSide,
    TrajectoryQueryResult,
)

POSTURE_LABELS: list[tuple[PostureKey, str, str, str]] = [
    ("low_block", "Khối Thấp Bảo Toàn", "Low Block (5-Back Lock)", "5-4-1 / 3-5-2"),
    ("balanced", "Cân Bằng Khối Trung Bình", "Balanced Mid-Block", "4-3-3"),
    ("high_press", "Pressing Tầm Cao", "High Press & Counter-Press", "4-2-3-1"),
    ("all_out_attack", "Tổng Lực Tấn Công", "All-Out Attack (Overload Box)", "3-2-5 / 4-2-4"),
]


def get_calibrated_posture_specs() -> list[tuple[PostureKey, str, str, str, float, float, float]]:
    """Return (posture_key, label_vi, label_en, formation_hint, attack_mult, defense_mult, sample_minutes)."""
    cal_p = get_calibrated_params().get("formation_postures", {})
    defaults = {
        "low_block": (0.76, 0.78, 2846.0),
        "balanced": (1.00, 1.00, 8602.0),
        "high_press": (1.16, 1.10, 9791.0),
        "all_out_attack": (1.39, 1.32, 1408.0),
    }
    specs: list[tuple[PostureKey, str, str, str, float, float, float]] = []
    for p_key, l_vi, l_en, hint in POSTURE_LABELS:
        d_att, d_def, d_min = defaults[p_key]
        row = cal_p.get(p_key, {})
        att_m = float(row.get("attack_mult", d_att))
        def_m = float(row.get("defense_mult", d_def))
        s_min = float(row.get("sample_minutes", d_min))
        specs.append((p_key, l_vi, l_en, hint, att_m, def_m, s_min))
    return specs


def compute_player_fatigue_factor(minutes_played: float) -> float:
    """
    Compute physical output retention factor in [0.68, 1.0] based on minutes on pitch.
    Starts decaying after `fatigue_onset_minute` (55') at `fatigue_decay_per_35m` (22% per 35').
    """
    cal = get_calibrated_params()
    onset = float(cal.get("fatigue_onset_minute", 55.0))
    slope = float(cal.get("fatigue_decay_per_35m", 0.22))
    if minutes_played <= onset:
        return 1.0
    decay = slope * ((minutes_played - onset) / 35.0)
    return round(max(0.68, min(1.0, 1.0 - decay)), 4)


def build_default_positional_roster(
    home_team: str,
    away_team: str,
    lambda_home_pre: float,
    lambda_away_pre: float,
    current_minute: float = 0.0,
) -> list[PlayerProfile]:
    """Generate a calibrated positional squad scaled to team pre-match xG when no external roster is supplied."""
    roster: list[PlayerProfile] = []
    template = [
        # (slot, pos, is_starter, xg_share, xa_share, def_imp, pen_conv)
        ("GK #1", "GK", True, 0.00, 0.01, 0.09, 0.42),
        ("RB #2", "DF", True, 0.04, 0.09, 0.13, 0.68),
        ("CB #4", "DF", True, 0.04, 0.03, 0.18, 0.65),
        ("CB #5", "DF", True, 0.05, 0.02, 0.19, 0.66),
        ("LB #3", "DF", True, 0.04, 0.10, 0.12, 0.69),
        ("DM #6", "MF", True, 0.06, 0.09, 0.16, 0.75),
        ("CM #8", "MF", True, 0.11, 0.16, 0.10, 0.79),
        ("AM #10", "MF", True, 0.18, 0.24, 0.03, 0.83),
        ("RW #7", "FW", True, 0.22, 0.19, -0.02, 0.82),
        ("LW #11", "FW", True, 0.21, 0.18, -0.03, 0.81),
        ("ST #9", "FW", True, 0.36, 0.12, -0.05, 0.87),
        # Bench substitutes
        ("Impact ST #19", "FW", False, 0.39, 0.14, -0.05, 0.85),
        ("Direct Winger #17", "FW", False, 0.27, 0.23, -0.02, 0.80),
        ("Playmaker #20", "MF", False, 0.19, 0.27, 0.02, 0.82),
        ("Anchor DM #16", "MF", False, 0.05, 0.07, 0.21, 0.74),
        ("Lock CB #15", "DF", False, 0.03, 0.02, 0.23, 0.64),
    ]
    for side, tname, lam in (("home", home_team, lambda_home_pre), ("away", away_team, lambda_away_pre)):
        scale = max(0.55, min(2.2, lam / 1.35))
        mins = max(0.0, float(current_minute))
        fat = compute_player_fatigue_factor(mins)
        for idx, (role, pos, is_st, xgs, xas, dfi, pconv) in enumerate(template, 1):
            roster.append(
                PlayerProfile(
                    player_id=f"{side}-slot-{idx}",
                    name=f"{tname} {role}",
                    team=side,  # type: ignore[arg-type]
                    jersey=idx,
                    position=pos,  # type: ignore[arg-type]
                    is_starter=is_st,
                    is_on_pitch=is_st,
                    minutes_played=mins if is_st else 0.0,
                    fatigue_factor=fat if is_st else 1.0,
                    xg_per90=round(xgs * scale, 3),
                    xa_per90=round(xas * scale, 3),
                    defensive_impact_per90=round(dfi, 3),
                    penalty_conversion=pconv,
                    gk_penalty_save_pct=0.20 if pos == "GK" else 0.05,
                    source="positional_prior",
                )
            )
    return roster


def _window_goal_probs(
    engine: TrajectoryEngine,
    minute: float,
    added_time: int,
    lam_h_rem: float,
    lam_a_rem: float,
    window_minutes: float,
) -> tuple[float, float, float]:
    """Return (any_goal, home_scores_in_window, away_scores_in_window) over [t, t + window]."""
    full_end = float(engine.total_minutes + added_time)
    if minute >= full_end - 1e-9 or (lam_h_rem + lam_a_rem) <= 1e-9:
        return 0.0, 0.0, 0.0
    phi_now = phi_time(minute, total_minutes=engine.total_minutes, added_time=added_time)
    if phi_now <= 1e-9:
        return 0.0, 0.0, 0.0
    t_next = min(full_end, minute + window_minutes)
    phi_next = phi_time(t_next, total_minutes=engine.total_minutes, added_time=added_time)
    frac = max(0.0, min(1.0, (phi_now - phi_next) / phi_now))
    lh_w = lam_h_rem * frac
    la_w = lam_a_rem * frac
    p_any = 1.0 - math.exp(-(lh_w + la_w))
    p_h = 1.0 - math.exp(-lh_w)
    p_a = 1.0 - math.exp(-la_w)
    return p_any, p_h, p_a


def compute_goal_timing_threat(
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
) -> GoalThreatOutlook:
    """Compute pure football immediate goal & conceding risk over the next 5'/10'/15'."""
    t = query_result.minute
    added = query_result.added_time
    lh = query_result.remaining_xg.home
    la = query_result.remaining_xg.away
    st = query_result.state

    p5, _, _ = _window_goal_probs(engine, t, added, lh, la, 5.0)
    p10, p10_h, p10_a = _window_goal_probs(engine, t, added, lh, la, 10.0)
    p15, _, _ = _window_goal_probs(engine, t, added, lh, la, 15.0)

    total_rem = lh + la
    p_no_more = math.exp(-total_rem) if total_rem > 1e-12 else 1.0
    p_at_least_one = max(0.0, 1.0 - p_no_more)
    if total_rem > 1e-12:
        p_next_h = p_at_least_one * (lh / total_rem)
        p_next_a = p_at_least_one * (la / total_rem)
    else:
        p_next_h, p_next_a = 0.0, 0.0

    m = query_result.score_matrix_11x11
    home_cs = sum(m[i][0] for i in range(11)) if st.away_goals == 0 else 0.0
    away_cs = sum(m[0][j] for j in range(11)) if st.home_goals == 0 else 0.0

    return GoalThreatOutlook(
        next_5m=round(p5, 4),
        next_10m=round(p10, 4),
        next_15m=round(p15, 4),
        home_concede_10m=round(p10_a, 4),
        away_concede_10m=round(p10_h, 4),
        next_goal_home=round(p_next_h, 4),
        next_goal_away=round(p_next_a, 4),
        no_more_goals=round(p_no_more, 4),
        home_clean_sheet=round(home_cs, 4),
        away_clean_sheet=round(away_cs, 4),
    )


def _classify_shot_zone(shot: ShotEvent) -> PitchZoneKey:
    """Classify shot coordinates (x, y) into 4 tactical pitch zones."""
    dist_x = (100.0 - shot.x) if shot.team == "home" else shot.x
    if dist_x > 18.0:
        return "long_range"
    if 36.0 <= shot.y <= 64.0:
        return "central_box"
    if shot.team == "home":
        return "left_channel" if shot.y < 36.0 else "right_channel"
    return "right_channel" if shot.y < 36.0 else "left_channel"


def compute_zone_and_finishing_diagnostics(
    shots: list[ShotEvent],
    live_stats: LiveTacticalStats,
    state: MatchStateSnapshot,
) -> tuple[list[PitchZoneMetric], TeamFinishingDiagnostic, TeamFinishingDiagnostic]:
    """Compute 4-zone pitch xG concentration and Finishing Efficiency (Goals - xG) for both sides."""
    zone_meta: list[tuple[PitchZoneKey, str, str]] = [
        ("central_box", "Khu Vực Trung Lộ (Vòng Cấm)", "Central Danger Box"),
        ("left_channel", "Hành Lang Trái / Nách Trái", "Left Channel & Half-Space"),
        ("right_channel", "Hành Lang Phải / Nách Phải", "Right Channel & Half-Space"),
        ("long_range", "Sút Xa Ngoài Vòng Cấm", "Long Range (Outside Box)"),
    ]
    buckets: dict[PitchZoneKey, dict[str, float]] = {
        k: {"hs": 0, "as": 0, "hxg": 0.0, "axg": 0.0} for k, _, _ in zone_meta
    }
    for sh in shots:
        z = _classify_shot_zone(sh)
        if sh.team == "home":
            buckets[z]["hs"] += 1
            buckets[z]["hxg"] += sh.xg
        else:
            buckets[z]["as"] += 1
            buckets[z]["axg"] += sh.xg

    total_h_xg = sum(v["hxg"] for v in buckets.values())
    total_a_xg = sum(v["axg"] for v in buckets.values())

    zones: list[PitchZoneMetric] = []
    for key, l_vi, l_en in zone_meta:
        b = buckets[key]
        zones.append(
            PitchZoneMetric(
                zone=key,
                label_vi=l_vi,
                label_en=l_en,
                home_shots=int(b["hs"]),
                away_shots=int(b["as"]),
                home_xg=round(b["hxg"], 2),
                away_xg=round(b["axg"], 2),
                home_share_pct=round((b["hxg"] / total_h_xg) * 100.0, 1) if total_h_xg > 1e-6 else 0.0,
                away_share_pct=round((b["axg"] / total_a_xg) * 100.0, 1) if total_a_xg > 1e-6 else 0.0,
            )
        )

    def _build_team_diag(side: TeamSide) -> TeamFinishingDiagnostic:
        is_home = side == "home"
        goals = state.home_goals if is_home else state.away_goals
        xg = live_stats.home_xg if is_home else live_stats.away_xg
        sh_cnt = live_stats.home_shots if is_home else live_stats.away_shots
        sot = live_stats.home_sot if is_home else live_stats.away_sot
        bc = live_stats.home_big_chances if is_home else live_stats.away_big_chances
        delta = round(goals - xg, 2)
        xg_per_sh = round(xg / sh_cnt, 2) if sh_cnt > 0 else 0.0

        primary = max(zones, key=lambda z: z.home_xg if is_home else z.away_xg)
        has_shots = (primary.home_xg if is_home else primary.away_xg) > 0.0
        p_vi = primary.label_vi if has_shots else "Chưa có cú sút"
        p_en = primary.label_en if has_shots else "No shots yet"

        if delta >= 0.45:
            v_vi = f"Dứt điểm cực sắc bén (+{delta:.2f} bàn so với xG)"
            v_en = f"Clinical finishing (+{delta:.2f} goals above xG)"
        elif delta <= -0.55:
            v_vi = f"Phung phí cơ hội ({delta:.2f} bàn so với xG) — cần chỉnh thước ngắm"
            v_en = f"Wasteful finishing ({delta:.2f} goals vs xG) — creating but missing"
        else:
            v_vi = "Hiệu suất dứt điểm đúng kỳ vọng xG"
            v_en = "Finishing in line with expected shot quality"

        return TeamFinishingDiagnostic(
            team=side,
            goals=goals,
            xg=round(xg, 2),
            finishing_delta=delta,
            shots=sh_cnt,
            sot=sot,
            big_chances=bc,
            xg_per_shot=xg_per_sh,
            primary_zone_vi=p_vi,
            primary_zone_en=p_en,
            verdict_vi=v_vi,
            verdict_en=v_en,
        )

    return zones, _build_team_diag("home"), _build_team_diag("away")


def _evaluate_modified_rates(
    engine: TrajectoryEngine,
    base_q: TrajectoryQueryResult,
    focus_side: TeamSide,
    attack_mult: float,
    defense_mult: float,
    knockout_config: KnockoutConfig,
    roster_override: list[PlayerProfile] | None = None,
) -> tuple[float, float, float, float, float, float | None]:
    """Evaluate modified (lam_h, lam_a) returning (win, draw, loss, clean_sheet, concede_10m, qualify)."""
    if focus_side == "home":
        lh = base_q.remaining_xg.home * attack_mult
        la = base_q.remaining_xg.away * defense_mult
    else:
        lh = base_q.remaining_xg.home * defense_mult
        la = base_q.remaining_xg.away * attack_mult

    rho = engine.rho * base_q.phi_time
    st = base_q.state
    delta_grid = remaining_goals_distribution(lh, la, rho_effective=rho)
    matrix = build_score_matrix_11x11(delta_grid, home_goals=st.home_goals, away_goals=st.away_goals)
    probs = aggregate_match_probabilities(matrix)
    p_h, p_d, p_a = probs.home_win, probs.draw, probs.away_win

    _, p10_h, p10_a = _window_goal_probs(engine, base_q.minute, base_q.added_time, lh, la, 10.0)
    if focus_side == "home":
        win_p, loss_p = p_h, p_a
        cs_p = sum(matrix[i][0] for i in range(11)) if st.away_goals == 0 else 0.0
        concede_10m = p10_a
    else:
        win_p, loss_p = p_a, p_h
        cs_p = sum(matrix[0][j] for j in range(11)) if st.home_goals == 0 else 0.0
        concede_10m = p10_h

    qual_p: float | None = None
    if knockout_config.enabled:
        sim_q = TrajectoryQueryResult(
            minute=base_q.minute,
            added_time=base_q.added_time,
            phi_time=base_q.phi_time,
            bayesian_multiplier_home=base_q.bayesian_multiplier_home,
            bayesian_multiplier_away=base_q.bayesian_multiplier_away,
            state=st,
            remaining_xg=RemainingXG(home=lh, away=la),
            probabilities=MatchProbabilities(home_win=p_h, draw=p_d, away_win=p_a),
            score_matrix_11x11=matrix.tolist(),
            top_exact_scores=[],
        )
        ko_res = evaluate_knockout_qualification(
            sim_q,
            engine.lambda_home_pre * (attack_mult if focus_side == "home" else defense_mult),
            engine.lambda_away_pre * (defense_mult if focus_side == "home" else attack_mult),
            knockout_config,
            roster=roster_override,
        )
        qual_p = ko_res.home_qualify_prob if focus_side == "home" else ko_res.away_qualify_prob

    return win_p, p_d, loss_p, cs_p, concede_10m, qual_p


def compute_player_swap_multipliers(
    starter_out: PlayerProfile,
    sub_in: PlayerProfile,
    team_lambda_pre: float,
) -> tuple[float, float, float]:
    """
    Compute exact (attack_mult, defense_mult, starter_fatigue_pct) when replacing `starter_out`
    with fresh bench substitute `sub_in`, accounting for starter minute-based fatigue decay.

    Note: `defense_mult` < 1.0 tightens defense (reduces opponent remaining expected goals).
    """
    fat = compute_player_fatigue_factor(starter_out.minutes_played)
    fatigue_loss_pct = round((1.0 - fat) * 100.0, 1)

    att_out_eff = (starter_out.xg_per90 + 0.70 * starter_out.xa_per90) * fat
    att_in_eff = sub_in.xg_per90 + 0.70 * sub_in.xa_per90

    def_out_eff = starter_out.defensive_impact_per90 * fat
    def_in_eff = sub_in.defensive_impact_per90

    denom = max(0.85, float(team_lambda_pre))
    att_mult = max(0.70, min(1.45, 1.0 + (att_in_eff - att_out_eff) / denom))
    def_mult = max(0.70, min(1.38, 1.0 - (def_in_eff - def_out_eff)))
    return round(att_mult, 4), round(def_mult, 4), fatigue_loss_pct


def simulate_single_player_swap(
    engine: TrajectoryEngine,
    base_q: TrajectoryQueryResult,
    focus_side: TeamSide,
    starter_out: PlayerProfile,
    sub_in: PlayerProfile,
    knockout_config: KnockoutConfig,
    full_roster: list[PlayerProfile] | None = None,
) -> PlayerSwapRecommendation:
    """Evaluate exact Win%, Concede-10'%, Qualify% (including shootout taker update!) for one Starter -> Sub swap."""
    base_win, _base_d, _base_l, _base_cs, base_c10, base_qual = _evaluate_modified_rates(
        engine=engine,
        base_q=base_q,
        focus_side=focus_side,
        attack_mult=1.0,
        defense_mult=1.0,
        knockout_config=knockout_config,
        roster_override=full_roster,
    )
    team_lam_pre = engine.lambda_home_pre if focus_side == "home" else engine.lambda_away_pre
    att_m, def_m, fat_pct = compute_player_swap_multipliers(starter_out, sub_in, team_lam_pre)

    # Update simulated on-pitch flags so penalty shootout 5-taker DP also reflects the sub!
    swapped_roster: list[PlayerProfile] | None = None
    if full_roster:
        swapped_roster = []
        for p in full_roster:
            if p.player_id == starter_out.player_id:
                swapped_roster.append(p.model_copy(update={"is_on_pitch": False}))
            elif p.player_id == sub_in.player_id:
                swapped_roster.append(p.model_copy(update={"is_on_pitch": True}))
            else:
                swapped_roster.append(p)

    w, _d, _loss, _cs, c10, qp = _evaluate_modified_rates(
        engine=engine,
        base_q=base_q,
        focus_side=focus_side,
        attack_mult=att_m,
        defense_mult=def_m,
        knockout_config=knockout_config,
        roster_override=swapped_roster,
    )
    wd = round(w - base_win, 4)
    c10d = round(c10 - base_c10, 4)
    qd = round(qp - base_qual, 4) if (qp is not None and base_qual is not None) else None

    rem_own = base_q.remaining_xg.home if focus_side == "home" else base_q.remaining_xg.away
    rem_opp = base_q.remaining_xg.away if focus_side == "home" else base_q.remaining_xg.home
    proj_net_goals_delta = round(rem_own * (att_m - 1.0) - rem_opp * (def_m - 1.0), 3)

    att_pct = round((att_m - 1.0) * 100.0, 1)
    def_pct = round((def_m - 1.0) * 100.0, 1)

    fat_note_vi = f", thể lực giảm {fat_pct:.0f}%" if fat_pct >= 2.0 else ""
    fat_note_en = f", -{fat_pct:.0f}% fatigue" if fat_pct >= 2.0 else ""

    r_vi = (
        f"Rút {starter_out.name} ({starter_out.position}, {int(round(starter_out.minutes_played))}'{fat_note_vi}) → "
        f"Tung {sub_in.name} ({sub_in.position}, {sub_in.xg_per90:.2f} xG/90 · {sub_in.xa_per90:.2f} xA/90): "
        f"Công {att_pct:+.1f}%, Thủ đối phương {def_pct:+.1f}%."
    )
    r_en = (
        f"Off {starter_out.name} ({starter_out.position}, {int(round(starter_out.minutes_played))}'{fat_note_en}) → "
        f"On {sub_in.name} ({sub_in.position}, {sub_in.xg_per90:.2f} xG/90 · {sub_in.xa_per90:.2f} xA/90): "
        f"Attack {att_pct:+.1f}%, Opp Threat {def_pct:+.1f}%."
    )

    return PlayerSwapRecommendation(
        swap_id=f"{starter_out.player_id}__to__{sub_in.player_id}",
        starter_out=starter_out,
        sub_in=sub_in,
        starter_fatigue_pct=fat_pct,
        attack_mult=att_m,
        defense_mult=def_m,
        attack_delta_pct=att_pct,
        defense_delta_pct=def_pct,
        win_prob=round(w, 4),
        win_delta=wd,
        concede_10m_delta=c10d,
        qualify_delta=qd,
        projected_goals_delta=proj_net_goals_delta,
        rationale_vi=r_vi,
        rationale_en=r_en,
    )


def evaluate_coach_decision_lab(
    match_id: str,
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
    home_team: str,
    away_team: str,
    focus_side: TeamSide = "home",
    knockout_config: KnockoutConfig | None = None,
    roster: list[PlayerProfile] | None = None,
) -> CoachDecisionLabResponse:
    """Evaluate StatsBomb-calibrated Tactical Postures, Real Starter->Sub Swaps & Optimal Switch-Minute Timeline."""
    ko_cfg = knockout_config or KnockoutConfig()
    focus_team = home_team if focus_side == "home" else away_team
    opp_team = away_team if focus_side == "home" else home_team

    effective_roster = (
        roster
        if (roster and any(p.team == focus_side for p in roster))
        else build_default_positional_roster(
            home_team=home_team,
            away_team=away_team,
            lambda_home_pre=engine.lambda_home_pre,
            lambda_away_pre=engine.lambda_away_pre,
            current_minute=query_result.minute,
        )
    )

    base_win, base_draw, base_loss, _base_cs, _base_c10, base_qual = _evaluate_modified_rates(
        engine=engine,
        base_q=query_result,
        focus_side=focus_side,
        attack_mult=1.0,
        defense_mult=1.0,
        knockout_config=ko_cfg,
        roster_override=effective_roster,
    )

    def _objective(win_p: float, draw_p: float, qual_p: float | None) -> float:
        if ko_cfg.enabled and qual_p is not None:
            return qual_p
        return (3.0 * win_p + 1.0 * draw_p) / 3.0

    posture_specs = get_calibrated_posture_specs()
    postures: list[TacticalPostureOption] = []
    best_obj = -1.0
    best_posture: PostureKey = "balanced"

    for p_key, l_vi, l_en, formation, att_m, def_m, s_mins in posture_specs:
        w, d, loss, cs, c10, qp = _evaluate_modified_rates(
            engine=engine,
            base_q=query_result,
            focus_side=focus_side,
            attack_mult=att_m,
            defense_mult=def_m,
            knockout_config=ko_cfg,
            roster_override=effective_roster,
        )
        obj = _objective(w, d, qp)
        if obj > best_obj + 1e-6:
            best_obj = obj
            best_posture = p_key

        w_delta = round(w - base_win, 4)
        nl_delta = round((w + d) - (base_win + base_draw), 4)
        q_delta = round(qp - base_qual, 4) if (qp is not None and base_qual is not None) else None
        att_pct = int(round((att_m - 1.0) * 100))

        if p_key == "low_block":
            r_vi = f"Hiệu chỉnh StatsBomb: Giảm nguy cơ thủng lưới 10' còn {c10 * 100:.1f}%, sạch lưới {cs * 100:.1f}%."
            r_en = f"StatsBomb-fitted block: cuts next-10' conceding risk to {c10 * 100:.1f}% ({cs * 100:.1f}% clean sheet)."
        elif p_key == "high_press":
            r_vi = f"Đẩy tốc độ tạo xG {att_pct:+d}% (Thắng {w * 100:.1f}%), rủi ro chuyển trạng thái {c10 * 100:.1f}%/10'."
            r_en = f"Boosts xG creation {att_pct:+d}% ({w * 100:.1f}% win), with {c10 * 100:.1f}%/10' transition exposure."
        elif p_key == "all_out_attack":
            r_vi = f"Dồn quân vòng cấm ({att_pct:+d}% tấn công) — tối ưu khi buộc phải gỡ bàn muộn (Thắng {w * 100:.1f}%)."
            r_en = f"Box overload ({att_pct:+d}% attack) — calibrated for late-game chasing ({w * 100:.1f}% win)."
        else:
            r_vi = "Duy trì cự ly đội hình tiêu chuẩn (tham chiếu 1.00× trên tập dữ liệu StatsBomb)."
            r_en = "Maintains baseline spacing (1.00× reference posture across StatsBomb match corpus)."

        postures.append(
            TacticalPostureOption(
                posture=p_key,
                label_vi=l_vi,
                label_en=l_en,
                formation_hint=formation,
                attack_mult=att_m,
                defense_mult=def_m,
                sample_minutes=s_mins,
                win_prob=round(w, 4),
                draw_prob=round(d, 4),
                loss_prob=round(loss, 4),
                win_delta=w_delta,
                not_lose_delta=nl_delta,
                clean_sheet_prob=round(cs, 4),
                concede_10m_prob=round(c10, 4),
                qualify_prob=round(qp, 4) if qp is not None else None,
                qualify_delta=q_delta,
                is_recommended=False,
                rationale_vi=r_vi,
                rationale_en=r_en,
            )
        )

    for opt in postures:
        if opt.posture == best_posture:
            opt.is_recommended = True

    rec_opt = next(o for o in postures if o.posture == best_posture)
    if ko_cfg.enabled and rec_opt.qualify_delta is not None and rec_opt.qualify_prob is not None:
        qd_pct = rec_opt.qualify_delta * 100.0
        call_vi = (
            f"Khuyến nghị cho HLV {focus_team}: Chuyển sang {rec_opt.label_vi} ({rec_opt.formation_hint}) "
            f"→ xác suất đi tiếp {rec_opt.qualify_prob * 100:.1f}% ({qd_pct:+.1f}%)."
        )
        call_en = (
            f"Coach call for {focus_team}: Shift to {rec_opt.label_en} ({rec_opt.formation_hint}) "
            f"→ {rec_opt.qualify_prob * 100:.1f}% to qualify ({qd_pct:+.1f}%)."
        )
    else:
        wd_pct = rec_opt.win_delta * 100.0
        call_vi = (
            f"Khuyến nghị cho HLV {focus_team}: {rec_opt.label_vi} ({rec_opt.formation_hint}) "
            f"tối ưu điểm kỳ vọng — Xác suất thắng {rec_opt.win_prob * 100:.1f}% ({wd_pct:+.1f}%)."
        )
        call_en = (
            f"Coach call for {focus_team}: {rec_opt.label_en} ({rec_opt.formation_hint}) "
            f"maximizes expected match points — {rec_opt.win_prob * 100:.1f}% win ({wd_pct:+.1f}%)."
        )

    # Evaluate Real Starter Out -> Bench Player In Swaps
    on_pitch_side = [p for p in effective_roster if p.team == focus_side and p.is_on_pitch]
    bench_side = [p for p in effective_roster if p.team == focus_side and not p.is_on_pitch]

    outfield_starters = [p for p in on_pitch_side if p.position != "GK"] or on_pitch_side
    outfield_bench = [p for p in bench_side if p.position != "GK"] or bench_side

    candidate_swaps: list[PlayerSwapRecommendation] = []
    for st_out in outfield_starters:
        for sb_in in outfield_bench:
            rec_swap = simulate_single_player_swap(
                engine=engine,
                base_q=query_result,
                focus_side=focus_side,
                starter_out=st_out,
                sub_in=sb_in,
                knockout_config=ko_cfg,
                full_roster=effective_roster,
            )
            candidate_swaps.append(rec_swap)

    candidate_swaps.sort(
        key=lambda s: (
            s.qualify_delta if (ko_cfg.enabled and s.qualify_delta is not None) else s.win_delta,
            s.projected_goals_delta,
        ),
        reverse=True,
    )

    # Pick diverse top 5 swaps (avoiding the exact same bench sub 5 times in a row unless bench is tiny)
    top_swaps: list[PlayerSwapRecommendation] = []
    used_subs: set[str] = set()
    for sw in candidate_swaps:
        if sw.sub_in.player_id not in used_subs or len(outfield_bench) < 5:
            top_swaps.append(sw)
            used_subs.add(sw.sub_in.player_id)
            if len(top_swaps) == 5:
                break
    if len(top_swaps) < 5:
        for sw in candidate_swaps:
            if sw.swap_id not in {x.swap_id for x in top_swaps}:
                top_swaps.append(sw)
                if len(top_swaps) == 5:
                    break

    substitutions: list[SubstitutionImpactOption] = [
        SubstitutionImpactOption(
            sub_key=sw.swap_id,
            label_vi=f"{sw.sub_in.name} thay {sw.starter_out.name}",
            label_en=f"{sw.sub_in.name} for {sw.starter_out.name}",
            role_tag=f"{sw.starter_out.position}→{sw.sub_in.position} · ATT {sw.attack_delta_pct:+.0f}% · OPP {sw.defense_delta_pct:+.0f}%",
            attack_delta_pct=int(round(sw.attack_delta_pct)),
            defense_delta_pct=int(round(sw.defense_delta_pct)),
            win_prob=sw.win_prob,
            win_delta=sw.win_delta,
            concede_10m_delta=sw.concede_10m_delta,
            qualify_delta=sw.qualify_delta,
            summary_vi=sw.rationale_vi,
            summary_en=sw.rationale_en,
        )
        for sw in top_swaps
    ]

    # Optimal Pivot-Minute Curve across remaining checkpoints
    lb_spec = next(s for s in posture_specs if s[0] == "low_block")
    hp_spec = next(s for s in posture_specs if s[0] == "high_press")
    cur_m = int(math.floor(query_result.minute))
    full_end = engine.total_minutes + query_result.added_time
    checkpoints = sorted({m for m in range(max(5, cur_m), min(full_end, 90) + 1, 5)} | {min(full_end, max(1, cur_m))})
    pivot_curve: list[PivotMinutePoint] = []
    optimal_lockdown_minute: int | None = None
    st = query_result.state

    for m_pt in checkpoints:
        q_pt = engine.query(
            minute=float(m_pt),
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=query_result.added_time,
        )
        lb_w, lb_d, _, _, _, lb_q = _evaluate_modified_rates(
            engine, q_pt, focus_side, lb_spec[4], lb_spec[5], ko_cfg, effective_roster
        )
        bal_w, bal_d, _, _, _, bal_q = _evaluate_modified_rates(
            engine, q_pt, focus_side, 1.00, 1.00, ko_cfg, effective_roster
        )
        hp_w, hp_d, _, _, _, hp_q = _evaluate_modified_rates(
            engine, q_pt, focus_side, hp_spec[4], hp_spec[5], ko_cfg, effective_roster
        )

        scores = {
            "low_block": _objective(lb_w, lb_d, lb_q),
            "balanced": _objective(bal_w, bal_d, bal_q),
            "high_press": _objective(hp_w, hp_d, hp_q),
        }
        opt_p: PostureKey = max(scores, key=lambda k: scores[k])  # type: ignore[assignment]
        if opt_p == "low_block" and optimal_lockdown_minute is None:
            optimal_lockdown_minute = m_pt
        pivot_curve.append(
            PivotMinutePoint(
                minute=m_pt,
                low_block_win=round(lb_q if (ko_cfg.enabled and lb_q is not None) else lb_w, 4),
                balanced_win=round(bal_q if (ko_cfg.enabled and bal_q is not None) else bal_w, 4),
                high_press_win=round(hp_q if (ko_cfg.enabled and hp_q is not None) else hp_w, 4),
                optimal_posture=opt_p,
            )
        )

    return CoachDecisionLabResponse(
        match_id=match_id,
        minute=round(query_result.minute, 1),
        focus_side=focus_side,
        focus_team=focus_team,
        opponent_team=opp_team,
        baseline_win_prob=round(base_win, 4),
        baseline_draw_prob=round(base_draw, 4),
        baseline_loss_prob=round(base_loss, 4),
        baseline_qualify_prob=round(base_qual, 4) if base_qual is not None else None,
        recommended_posture=best_posture,
        headline_call_vi=call_vi,
        headline_call_en=call_en,
        optimal_lockdown_minute=optimal_lockdown_minute,
        posture_source="statsbomb_calibrated",
        postures=postures,
        substitutions=substitutions,
        player_swaps=top_swaps,
        on_pitch_roster=on_pitch_side,
        bench_roster=bench_side,
        pivot_curve=pivot_curve,
    )

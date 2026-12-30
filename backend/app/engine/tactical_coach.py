"""Coach's Tactical Lab: Real Starter->Sub Roster Swaps & Pitch Zone Diagnostics."""

from __future__ import annotations

import math

from app.engine import inplay_model
from app.engine.fitted_params import get_fitted_params
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.score_matrix import aggregate_match_probabilities
from app.engine.trajectory import TrajectoryEngine
from app.schemas.analytics_schema import (
    CoachDecisionLabResponse,
    GoalThreatOutlook,
    PitchZoneKey,
    PitchZoneMetric,
    PlayerSwapRecommendation,
    ShotEvent,
    SubstitutionImpactOption,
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


def compute_player_fatigue_factor(minutes_played: float) -> float:
    """
    Physical output retention factor in [floor, 1.0] by minutes on the pitch, fitted on StatsBomb pressing rates:
    flat until `fatigue_onset_minute`, then linear at `fatigue_decay_per_35m`, held at `fatigue_floor` (the fitted
    value at the longest spell observed) beyond the data.
    """
    fp = get_fitted_params()
    onset, slope, floor = fp.fatigue_onset_minute, fp.fatigue_decay_per_35m, fp.fatigue_floor
    if minutes_played <= onset:
        return 1.0
    decay = slope * ((minutes_played - onset) / 35.0)
    return round(max(floor, min(1.0, 1.0 - decay)), 4)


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
    phi_now = inplay_model.remaining_share(minute, engine.total_minutes, added_time, engine.params)
    if phi_now <= 1e-9:
        return 0.0, 0.0, 0.0
    t_next = min(full_end, minute + window_minutes)
    phi_next = inplay_model.remaining_share(t_next, engine.total_minutes, added_time, engine.params)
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


# Zones follow the pitch markings (Law 1; StatsBomb pitch 120 x 80 yards, shot x / y are % of length / width):
# outside the 18-yard penalty area = long range; inside it, the goal-area width (20 yards, centred) = central.
PENALTY_AREA_DEPTH_PCT = 18.0 / 120.0 * 100.0
GOAL_AREA_Y_PCT = (30.0 / 80.0 * 100.0, 50.0 / 80.0 * 100.0)
Z_95 = 1.959964  # two-sided 95% normal quantile


def _classify_shot_zone(shot: ShotEvent) -> PitchZoneKey:
    """Classify shot coordinates (x, y) into 4 pitch zones."""
    dist_x = (100.0 - shot.x) if shot.team == "home" else shot.x
    if dist_x > PENALTY_AREA_DEPTH_PCT:
        return "long_range"
    lo, hi = GOAL_AREA_Y_PCT
    if lo <= shot.y <= hi:
        return "central_box"
    if shot.team == "home":
        return "left_channel" if shot.y < lo else "right_channel"
    return "right_channel" if shot.y < lo else "left_channel"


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
        delta = round(goals - xg, 2)
        # sampling SD of goals given the shots taken (sum of Bernoulli(xG) variances); a 95% band flags luck vs skill
        side_xgs = [sh.xg for sh in shots if sh.team == side]
        sd_goals = math.sqrt(sum(x * (1.0 - x) for x in side_xgs)) if side_xgs else math.sqrt(max(xg, 0.0))
        xg_per_sh = round(xg / sh_cnt, 2) if sh_cnt > 0 else 0.0

        primary = max(zones, key=lambda z: z.home_xg if is_home else z.away_xg)
        has_shots = (primary.home_xg if is_home else primary.away_xg) > 0.0
        p_vi = primary.label_vi if has_shots else "Chưa có cú sút"
        p_en = primary.label_en if has_shots else "No shots yet"

        if sd_goals > 0.0 and delta >= Z_95 * sd_goals:
            v_vi = f"Dứt điểm cực sắc bén (+{delta:.2f} bàn so với xG)"
            v_en = f"Clinical finishing (+{delta:.2f} goals above xG)"
        elif sd_goals > 0.0 and delta <= -Z_95 * sd_goals:
            v_vi = f"Phung phí cơ hội ({delta:.2f} bàn so với xG) — cần chỉnh thước ngắm"
            v_en = f"Wasteful finishing ({delta:.2f} goals vs xG) — creating but missing"
        else:
            v_vi = "Hiệu suất dứt điểm trong biên dao động ngẫu nhiên của xG (95%)"
            v_en = "Finishing within normal xG variance (95% band)"

        return TeamFinishingDiagnostic(
            team=side,
            goals=goals,
            xg=round(xg, 2),
            finishing_delta=delta,
            shots=sh_cnt,
            sot=sot,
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
    shootout_winner: TeamSide | None = None,
) -> tuple[float, float, float, float, float, float | None]:
    """Evaluate modified (lam_h, lam_a) returning (win, draw, loss, clean_sheet, concede_10m, qualify)."""
    rem_h, rem_a = base_q.exact_remaining_xg
    if focus_side == "home":
        lh = rem_h * attack_mult
        la = rem_a * defense_mult
    else:
        lh = rem_h * defense_mult
        la = rem_a * attack_mult

    st = base_q.state
    matrix = inplay_model.scenario_matrix(
        engine.params, lh, la, st.home_goals, st.away_goals, base_q.phi_time, base_q.minute, engine.total_minutes
    )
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
            total_minutes=base_q.total_minutes,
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
            total_minutes=engine.total_minutes,
            shootout_winner=shootout_winner,
        )
        qual_p = ko_res.home_qualify_prob if focus_side == "home" else ko_res.away_qualify_prob

    return win_p, p_d, loss_p, cs_p, concede_10m, qual_p


def compute_player_swap_multipliers(
    starter_out: PlayerProfile,
    sub_in: PlayerProfile,
    team_on_pitch: list[PlayerProfile],
) -> tuple[float, float, float]:
    """
    (attack_mult, defense_mult, starter_fatigue_pct) for replacing `starter_out` with the fresh `sub_in`.

    A player's attacking involvement is xG/90 + xA/90 (shots taken + shots created); the team's remaining scoring
    rate moves by the change in involvement as a share of the side's current on-pitch total, with the starter's
    output scaled by the fitted fatigue factor. No player-level defensive effect is fitted, so defense_mult is 1.
    """
    fat = compute_player_fatigue_factor(starter_out.minutes_played)
    fatigue_loss_pct = round((1.0 - fat) * 100.0, 1)

    def _inv(p: PlayerProfile) -> float:
        return p.xg_per90 + p.xa_per90

    team_total = sum(_inv(p) * compute_player_fatigue_factor(p.minutes_played) for p in team_on_pitch)
    if team_total <= 0.0:
        return 1.0, 1.0, fatigue_loss_pct
    att_mult = 1.0 + (_inv(sub_in) - _inv(starter_out) * fat) / team_total
    return round(att_mult, 4), 1.0, fatigue_loss_pct


def _position(p: PlayerProfile) -> str:
    return p.position if p.position_known else "?"


def simulate_single_player_swap(
    engine: TrajectoryEngine,
    base_q: TrajectoryQueryResult,
    focus_side: TeamSide,
    starter_out: PlayerProfile,
    sub_in: PlayerProfile,
    knockout_config: KnockoutConfig,
    full_roster: list[PlayerProfile] | None = None,
    shootout_winner: TeamSide | None = None,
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
        shootout_winner=shootout_winner,
    )
    team_on_pitch = [p for p in (full_roster or []) if p.team == focus_side and p.is_on_pitch] or [starter_out]
    att_m, def_m, fat_pct = compute_player_swap_multipliers(starter_out, sub_in, team_on_pitch)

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
        shootout_winner=shootout_winner,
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
        f"Rút {starter_out.name} ({_position(starter_out)}, {int(round(starter_out.minutes_played))}'{fat_note_vi}) → "
        f"Tung {sub_in.name} ({_position(sub_in)}, {sub_in.xg_per90:.2f} xG/90 · {sub_in.xa_per90:.2f} xA/90): "
        f"Công {att_pct:+.1f}%, Thủ đối phương {def_pct:+.1f}%."
    )
    r_en = (
        f"Off {starter_out.name} ({_position(starter_out)}, {int(round(starter_out.minutes_played))}'{fat_note_en}) → "
        f"On {sub_in.name} ({_position(sub_in)}, {sub_in.xg_per90:.2f} xG/90 · {sub_in.xa_per90:.2f} xA/90): "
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


# Law 3: five substitutions in 90 minutes, one more in extra time (competitions since 2020; older matches allowed fewer)
_SUBSTITUTIONS = 5


def max_substitutions(minute: float, total_minutes: int) -> int:
    """How many substitutes a side may have used by `minute`."""
    return _SUBSTITUTIONS + (1 if total_minutes > 90 and minute > 90.0 else 0)


def evaluate_coach_decision_lab(
    match_id: str,
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
    home_team: str,
    away_team: str,
    focus_side: TeamSide = "home",
    knockout_config: KnockoutConfig | None = None,
    roster: list[PlayerProfile] | None = None,
    shootout_winner: TeamSide | None = None,
) -> CoachDecisionLabResponse:
    """Evaluate the feed line-up's real Starter->Sub swaps for `focus_side`; the coach call names the best one.
    `shootout_winner`: as in `evaluate_knockout_qualification`, once the shoot-out is over."""
    ko_cfg = knockout_config or KnockoutConfig()
    focus_team = home_team if focus_side == "home" else away_team
    opp_team = away_team if focus_side == "home" else home_team

    # No line-up from the feed -> no player-level options (no invented squad)
    effective_roster = roster if (roster and any(p.team == focus_side for p in roster)) else []

    base_win, base_draw, base_loss, _base_cs, _base_c10, base_qual = _evaluate_modified_rates(
        engine=engine,
        base_q=query_result,
        focus_side=focus_side,
        attack_mult=1.0,
        defense_mult=1.0,
        knockout_config=ko_cfg,
        roster_override=effective_roster,
        shootout_winner=shootout_winner,
    )

    # Evaluate Real Starter Out -> Bench Player In Swaps
    on_pitch_side = [p for p in effective_roster if p.team == focus_side and p.is_on_pitch]
    # only players who can still come on (Law 3): nobody who has gone off, and nobody once the substitutions are used
    came_on = sum(
        p.team == focus_side and not p.is_starter and (p.is_on_pitch or p.minutes_played > 0.0) for p in effective_roster
    )
    sub_limit = max_substitutions(query_result.minute, engine.total_minutes)
    bench_side = [
        p for p in effective_roster
        if came_on < sub_limit
        and p.team == focus_side and not p.is_on_pitch and not p.is_starter and p.minutes_played <= 0.0
    ]

    outfield_starters = [p for p in on_pitch_side if p.position != "GK"] or on_pitch_side
    # suggested: outfield players only, so nobody whose position the source does not give (they may be a goalkeeper)
    outfield_bench = [p for p in bench_side if p.position_known and p.position != "GK"]

    candidate_swaps: list[PlayerSwapRecommendation] = []
    for st_out in outfield_starters:
        for sb_in in outfield_bench:
            candidate_swaps.append(
                simulate_single_player_swap(
                    engine=engine,
                    base_q=query_result,
                    focus_side=focus_side,
                    starter_out=st_out,
                    sub_in=sb_in,
                    knockout_config=ko_cfg,
                    full_roster=effective_roster,
                    shootout_winner=shootout_winner,
                )
            )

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
            role_tag=f"{_position(sw.starter_out)}→{sw.sub_in.position} · ATT {sw.attack_delta_pct:+.0f}% · OPP {sw.defense_delta_pct:+.0f}%",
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

    call_vi, call_en = _coach_call(
        focus_team, top_swaps, ko_cfg, base_qual,
        has_line_up=bool(on_pitch_side), bench=bench_side, limit_reached=sub_limit if came_on >= sub_limit else None,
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
        headline_call_vi=call_vi,
        headline_call_en=call_en,
        substitutions=substitutions,
        player_swaps=top_swaps,
        on_pitch_roster=on_pitch_side,
        bench_roster=bench_side,
    )


def _coach_call(
    focus_team: str,
    top_swaps: list[PlayerSwapRecommendation],
    ko_cfg: KnockoutConfig,
    base_qual: float | None,
    has_line_up: bool,
    bench: list[PlayerProfile],
    limit_reached: int | None,
) -> tuple[str, str]:
    """(vi, en) headline: the best substitution and what it does to the win chance (the chance to qualify in a
    knockout tie), or why there is none to suggest (no line-up, nobody left who can come on, positions not given)."""
    if has_line_up and limit_reached is not None:
        return (
            f"{focus_team} đã dùng hết {limit_reached} quyền thay người.",
            f"{focus_team} have used all {limit_reached} substitutions.",
        )
    if has_line_up and not bench:
        return (
            f"Danh sách đội hình không còn dự bị nào chưa vào sân của {focus_team}: không có phương án thay người để so sánh.",
            f"The line-up lists no unused substitute for {focus_team}: no substitution to weigh.",
        )
    if has_line_up and not top_swaps:
        return (
            f"Nguồn dữ liệu không cho biết vị trí của các cầu thủ dự bị {focus_team}: không gợi ý được phương án thay người.",
            f"The line-up does not say where {focus_team}'s substitutes play: no substitution to suggest.",
        )
    if not top_swaps:
        return (
            f"Chưa có đội hình từ nguồn dữ liệu cho {focus_team}: không có phương án thay người để so sánh.",
            f"No line-up from the feed for {focus_team}: no substitution to weigh.",
        )
    top = top_swaps[0]
    knockout = ko_cfg.enabled and top.qualify_delta is not None and base_qual is not None
    gain = top.qualify_delta if knockout and top.qualify_delta is not None else top.win_delta
    if gain <= 0.0:
        what_vi, what_en = ("xác suất đi tiếp", "chance to qualify") if knockout else ("xác suất thắng", "win chance")
        return (
            f"Khuyến nghị cho HLV {focus_team}: chưa có thay người nào tăng {what_vi}.",
            f"Coach call for {focus_team}: no substitution raises the {what_en}.",
        )
    swap_vi = f"{top.sub_in.name} thay {top.starter_out.name}"
    swap_en = f"{top.sub_in.name} for {top.starter_out.name}"
    if knockout and base_qual is not None:
        qual = (base_qual + gain) * 100.0
        return (
            f"Khuyến nghị cho HLV {focus_team}: {swap_vi} → xác suất đi tiếp {qual:.1f}% ({gain * 100.0:+.1f}%).",
            f"Coach call for {focus_team}: {swap_en} → {qual:.1f}% to qualify ({gain * 100.0:+.1f}%).",
        )
    return (
        f"Khuyến nghị cho HLV {focus_team}: {swap_vi} → xác suất thắng {top.win_prob * 100.0:.1f}% ({gain * 100.0:+.1f}%).",
        f"Coach call for {focus_team}: {swap_en} → {top.win_prob * 100.0:.1f}% win ({gain * 100.0:+.1f}%).",
    )

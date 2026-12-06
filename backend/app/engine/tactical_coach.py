"""Coach's Tactical Lab: Posture Optimizer, Bench Sub Simulator, Pitch Zone xG & Goal Threat Diagnostics."""

from __future__ import annotations

import math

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
    RemainingXG,
    TeamSide,
    TrajectoryQueryResult,
)

# (posture_key, label_vi, label_en, formation_hint, attack_mult, defense_mult)
# defense_mult < 1.0 tightens defense (lowers opponent lambda); > 1.0 opens space in transition
POSTURE_SPECS: list[tuple[PostureKey, str, str, str, float, float]] = [
    ("low_block", "Khối Thấp Bảo Toàn", "Low Block (Protect Lead)", "5-4-1", 0.68, 0.72),
    ("balanced", "Cân Bằng Khối Trung Bình", "Balanced Mid-Block", "4-3-3", 1.00, 1.00),
    ("high_press", "Pressing Tầm Cao", "High Press & Counter-Press", "4-2-3-1", 1.24, 1.18),
    ("all_out_attack", "Tổng Lực Tấn Công", "All-Out Attack (Overload Box)", "3-2-5", 1.44, 1.38),
]

# (sub_key, label_vi, label_en, role_tag, att_mult, def_mult)
SUBSTITUTION_SPECS: list[tuple[str, str, str, str, float, float]] = [
    ("fresh_striker", "Tung Tiền Đạo Tốc Độ (#9)", "Fresh Direct Striker (#9)", "ATT +18% · DEF +6%", 1.18, 1.06),
    ("defensive_anchor", "Tung Tiền Vệ Đánh Chặn (#6)", "Defensive Midfield Anchor (#6)", "ATT -7% · DEF -16%", 0.93, 0.84),
    ("wingback_overlap", "Thay Cặp Biên Dâng Cao", "Fresh Attacking Wingbacks", "ATT +13% · DEF +4%", 1.13, 1.04),
    ("fifth_defender", "Tăng Cường Trung Vệ Thứ 5", "5th Center-Back Lock", "ATT -18% · DEF -22%", 0.82, 0.78),
    ("creative_playmaker", "Tung Nhạc Trưởng Sáng Tạo (#10)", "Creative #10 Playmaker", "ATT +15% · DEF +7%", 1.15, 1.07),
]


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

    # Clean sheet probability from score matrix
    m = query_result.score_matrix_11x11
    home_cs = sum(m[i][0] for i in range(11)) if st.away_goals == 0 else 0.0
    away_cs = sum(m[0][j] for j in range(11)) if st.home_goals == 0 else 0.0

    return GoalThreatOutlook(
        next_5m=round(p5, 4),
        next_10m=round(p10, 4),
        next_15m=round(p15, 4),
        home_concede_10m=round(p10_a, 4),  # Away scoring in 10' = Home conceding risk
        away_concede_10m=round(p10_h, 4),  # Home scoring in 10' = Away conceding risk
        next_goal_home=round(p_next_h, 4),
        next_goal_away=round(p_next_a, 4),
        no_more_goals=round(p_no_more, 4),
        home_clean_sheet=round(home_cs, 4),
        away_clean_sheet=round(away_cs, 4),
    )


def _classify_shot_zone(shot: ShotEvent) -> PitchZoneKey:
    """Classify shot coordinates (x, y) into 4 tactical pitch zones."""
    # Distance to target goal line: Home attacks x -> 100, Away attacks x -> 0
    dist_x = (100.0 - shot.x) if shot.team == "home" else shot.x
    if dist_x > 18.0:
        return "long_range"
    if 36.0 <= shot.y <= 64.0:
        return "central_box"
    # Left/right from attacking team's perspective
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
        )
        qual_p = ko_res.home_qualify_prob if focus_side == "home" else ko_res.away_qualify_prob

    return win_p, p_d, loss_p, cs_p, concede_10m, qual_p


def evaluate_coach_decision_lab(
    match_id: str,
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
    home_team: str,
    away_team: str,
    focus_side: TeamSide = "home",
    knockout_config: KnockoutConfig | None = None,
) -> CoachDecisionLabResponse:
    """Evaluate all 4 Tactical Postures, 5 Bench Substitutions & Optimal Switch-Minute Timeline."""
    ko_cfg = knockout_config or KnockoutConfig()
    focus_team = home_team if focus_side == "home" else away_team
    opp_team = away_team if focus_side == "home" else home_team

    base_win, base_draw, base_loss, _base_cs, base_c10, base_qual = _evaluate_modified_rates(
        engine=engine,
        base_q=query_result,
        focus_side=focus_side,
        attack_mult=1.0,
        defense_mult=1.0,
        knockout_config=ko_cfg,
    )

    def _objective(win_p: float, draw_p: float, qual_p: float | None) -> float:
        if ko_cfg.enabled and qual_p is not None:
            return qual_p
        # Standard league expected points (3*Win + 1*Draw) / 3 normalized to [0, 1]
        return (3.0 * win_p + 1.0 * draw_p) / 3.0

    postures: list[TacticalPostureOption] = []
    best_obj = -1.0
    best_posture: PostureKey = "balanced"

    for p_key, l_vi, l_en, formation, att_m, def_m in POSTURE_SPECS:
        w, d, loss, cs, c10, qp = _evaluate_modified_rates(
            engine=engine,
            base_q=query_result,
            focus_side=focus_side,
            attack_mult=att_m,
            defense_mult=def_m,
            knockout_config=ko_cfg,
        )
        obj = _objective(w, d, qp)
        if obj > best_obj + 1e-6:
            best_obj = obj
            best_posture = p_key

        w_delta = round(w - base_win, 4)
        nl_delta = round((w + d) - (base_win + base_draw), 4)
        q_delta = round(qp - base_qual, 4) if (qp is not None and base_qual is not None) else None

        if p_key == "low_block":
            r_vi = f"Giảm nguy cơ thủng lưới 10' tới còn {c10 * 100:.1f}%, giữ sạch lưới {cs * 100:.1f}%."
            r_en = f"Cuts next-10' conceding risk to {c10 * 100:.1f}% with {cs * 100:.1f}% clean-sheet probability."
        elif p_key == "high_press":
            r_vi = f"Đẩy tốc độ ghi bàn +24% (Thắng {w * 100:.1f}%), chấp nhận rủi ro phản công {c10 * 100:.1f}%/10'."
            r_en = f"Boosts scoring rate +24% ({w * 100:.1f}% win), accepting {c10 * 100:.1f}%/10' transition risk."
        elif p_key == "all_out_attack":
            r_vi = f"Dồn quân vòng cấm (+44% tấn công) — tối ưu khi buộc phải ghi bàn muộn (Thắng {w * 100:.1f}%)."
            r_en = f"Maximum box overload (+44% attack) — suited for late-game chasing ({w * 100:.1f}% win)."
        else:
            r_vi = "Duy trì cự ly đội hình hiện tại, cân bằng kiểm soát bóng và chuyển trạng thái."
            r_en = "Maintains current spacing, balancing possession control and defensive transitions."

        postures.append(
            TacticalPostureOption(
                posture=p_key,
                label_vi=l_vi,
                label_en=l_en,
                formation_hint=formation,
                attack_mult=att_m,
                defense_mult=def_m,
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
    if ko_cfg.enabled and rec_opt.qualify_delta is not None:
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

    # Evaluate 5 bench substitution archetypes
    substitutions: list[SubstitutionImpactOption] = []
    for s_key, l_vi, l_en, role_tag, att_m, def_m in SUBSTITUTION_SPECS:
        w, d, _loss, _cs, c10, qp = _evaluate_modified_rates(
            engine=engine,
            base_q=query_result,
            focus_side=focus_side,
            attack_mult=att_m,
            defense_mult=def_m,
            knockout_config=ko_cfg,
        )
        wd = round(w - base_win, 4)
        c10d = round(c10 - base_c10, 4)
        qd = round(qp - base_qual, 4) if (qp is not None and base_qual is not None) else None
        if wd >= 0.004 or (qd is not None and qd >= 0.004):
            svi = f"Tác động tích cực ngay lập tức: Thắng {wd * 100:+.1f}%, nguy cơ thủng 10' {c10d * 100:+.1f}%."
            sen = f"Net positive bench lift: {wd * 100:+.1f}% win impact, {c10d * 100:+.1f}% 10' concede risk."
        elif c10d <= -0.015:
            svi = f"Gia cố phòng ngự mạnh ({c10d * 100:+.1f}% rủi ro thủng lưới 10'), phù hợp giữ tỉ số."
            sen = f"Strong defensive lock ({c10d * 100:+.1f}% 10' concede risk), ideal for protecting leads."
        else:
            svi = f"Điều chỉnh cân bằng thế trận (Thắng {wd * 100:+.1f}%, rủi ro 10' {c10d * 100:+.1f}%)."
            sen = f"Balanced tactical tweak ({wd * 100:+.1f}% win shift, {c10d * 100:+.1f}% 10' risk)."

        substitutions.append(
            SubstitutionImpactOption(
                sub_key=s_key,
                label_vi=l_vi,
                label_en=l_en,
                role_tag=role_tag,
                attack_delta_pct=int(round((att_m - 1.0) * 100)),
                defense_delta_pct=int(round((def_m - 1.0) * 100)),
                win_prob=round(w, 4),
                win_delta=wd,
                concede_10m_delta=c10d,
                qualify_delta=qd,
                summary_vi=svi,
                summary_en=sen,
            )
        )
    substitutions.sort(
        key=lambda s: (s.qualify_delta if s.qualify_delta is not None else s.win_delta),
        reverse=True,
    )

    # Optimal Pivot-Minute Curve across remaining checkpoints up to 90'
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
        lb_w, lb_d, _, _, _, lb_q = _evaluate_modified_rates(engine, q_pt, focus_side, 0.68, 0.72, ko_cfg)
        bal_w, bal_d, _, _, _, bal_q = _evaluate_modified_rates(engine, q_pt, focus_side, 1.00, 1.00, ko_cfg)
        hp_w, hp_d, _, _, _, hp_q = _evaluate_modified_rates(engine, q_pt, focus_side, 1.24, 1.18, ko_cfg)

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
        postures=postures,
        substitutions=substitutions,
        pivot_curve=pivot_curve,
    )

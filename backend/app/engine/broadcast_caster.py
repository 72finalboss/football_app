"""Broadcast & Caster Desk Engine: Auto-generated VI/EN on-air talking points, Exact Scoreline Forecast & Tactical Briefing."""

from __future__ import annotations

from app.engine.bayesian_live_stats import xg_known
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.momentum import event_minute_label, format_minute_label
from app.engine.trajectory import TrajectoryEngine
from app.schemas.analytics_schema import (
    BayesianAdjustmentSummary,
    BroadcastCasterDeskResponse,
    CasterTalkingPoint,
    CoachDecisionLabResponse,
    GoalThreatOutlook,
    KnockoutQualificationResult,
    NextGoalSwingPreview,
    PitchZoneMetric,
    PlayerWPAEntry,
    TeamFinishingDiagnostic,
)
from app.schemas.match_schema import (
    EventTimelineMarker,
    KnockoutConfig,
    LiveTacticalStats,
    TeamSide,
    TrajectoryQueryResult,
)


def compute_next_goal_swing(
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
    home_team: str,
    away_team: str,
    knockout_config: KnockoutConfig | None = None,
) -> NextGoalSwingPreview:
    """Instant on-air preview of Win% (and Qualify%) swings if Home or Away scores next right now."""
    st = query_result.state
    t = query_result.minute
    added = query_result.added_time
    ko_cfg = knockout_config or KnockoutConfig()

    q_if_h = engine.query(
        minute=t,
        home_goals=st.home_goals + 1,
        away_goals=st.away_goals,
        home_reds=st.home_reds,
        away_reds=st.away_reds,
        added_time=added,
    )
    q_if_a = engine.query(
        minute=t,
        home_goals=st.home_goals,
        away_goals=st.away_goals + 1,
        home_reds=st.home_reds,
        away_reds=st.away_reds,
        added_time=added,
    )

    h_swing = round((q_if_h.probabilities.home_win - query_result.probabilities.home_win) * 100.0, 1)
    a_swing = round((q_if_a.probabilities.away_win - query_result.probabilities.away_win) * 100.0, 1)

    hq_if_h: float | None = None
    hq_if_a: float | None = None
    if ko_cfg.enabled:
        ko_h = evaluate_knockout_qualification(
            q_if_h, engine.lambda_home_pre, engine.lambda_away_pre, ko_cfg, total_minutes=engine.total_minutes
        )
        ko_a = evaluate_knockout_qualification(
            q_if_a, engine.lambda_home_pre, engine.lambda_away_pre, ko_cfg, total_minutes=engine.total_minutes
        )
        hq_if_h = round(ko_h.home_qualify_prob, 4)
        hq_if_a = round(ko_a.home_qualify_prob, 4)

    if hq_if_h is not None and hq_if_a is not None:
        sum_vi = (
            f"Bàn thắng kế tiếp là bước ngoặt sống còn: Nếu {home_team} ghi bàn, cơ hội đi tiếp vọt lên "
            f"{hq_if_h * 100:.0f}%; nếu {away_team} lập công, cửa đi tiếp của {home_team} tụt còn {hq_if_a * 100:.0f}%!"
        )
        sum_en = (
            f"The next goal is seismic: if {home_team} strike next, their qualification chances surge to "
            f"{hq_if_h * 100:.0f}%; if {away_team} score, {home_team}'s qualification chance plummets to {hq_if_a * 100:.0f}%!"
        )
    else:
        sum_vi = (
            f"Nếu {home_team} ghi bàn tiếp theo → cơ hội thắng nhảy lên {q_if_h.probabilities.home_win * 100:.1f}% "
            f"({h_swing:+.1f}%). Nếu {away_team} lập công → cửa thắng của khách vọt lên "
            f"{q_if_a.probabilities.away_win * 100:.1f}% ({a_swing:+.1f}%)."
        )
        sum_en = (
            f"If {home_team} score next → win probability jumps to {q_if_h.probabilities.home_win * 100:.1f}% "
            f"({h_swing:+.1f}%). If {away_team} strike → away win probability surges to "
            f"{q_if_a.probabilities.away_win * 100:.1f}% ({a_swing:+.1f}%)."
        )

    return NextGoalSwingPreview(
        baseline=query_result.probabilities,
        if_home_scores=q_if_h.probabilities,
        if_away_scores=q_if_a.probabilities,
        home_goal_swing_pct=h_swing,
        away_goal_swing_pct=a_swing,
        home_qualify_if_home_scores=hq_if_h,
        home_qualify_if_away_scores=hq_if_a,
        summary_vi=sum_vi,
        summary_en=sum_en,
    )


def _best_swap_gain(coach_lab: CoachDecisionLabResponse) -> str:
    """The best substitution's change to the win chance (to the chance to qualify in a knockout tie), or a dash."""
    if not coach_lab.player_swaps:
        return "—"
    top = coach_lab.player_swaps[0]
    gain = top.qualify_delta if top.qualify_delta is not None else top.win_delta
    return f"{gain * 100.0:+.1f}%"


def _threat_zone(zones: list[PitchZoneMetric], side: TeamSide) -> PitchZoneMetric | None:
    """The zone where a side's shots add up to the most xG; None when no shot of theirs has a position."""
    top = max(zones, key=lambda z: z.home_xg if side == "home" else z.away_xg, default=None)
    return top if top is not None and (top.home_xg if side == "home" else top.away_xg) > 0.0 else None


def build_caster_desk(
    match_id: str,
    home_team: str,
    away_team: str,
    home_short: str,
    away_short: str,
    engine: TrajectoryEngine,
    query_result: TrajectoryQueryResult,
    live_stats: LiveTacticalStats,
    bayesian: BayesianAdjustmentSummary,
    markers: list[EventTimelineMarker],
    pitch_zones: list[PitchZoneMetric],
    home_finishing: TeamFinishingDiagnostic,
    away_finishing: TeamFinishingDiagnostic,
    mvp: PlayerWPAEntry | None,
    knockout: KnockoutQualificationResult,
    knockout_config: KnockoutConfig,
    goal_threat: GoalThreatOutlook,
    coach_lab: CoachDecisionLabResponse,
    finished: bool = False,
) -> BroadcastCasterDeskResponse:
    """Assemble live commentary talking points, Exact Scoreline Forecast, Next-Goal Swing & Tactical Briefing.
    `finished`: the final whistle has gone, so nothing is said about the next goal or the pressure right now."""
    st = query_result.state
    score_text = f"{st.home_goals}–{st.away_goals}"
    now = format_minute_label(query_result.minute, engine.total_minutes)
    has_xg = xg_known(live_stats, st)
    zone_h, zone_a = _threat_zone(pitch_zones, "home"), _threat_zone(pitch_zones, "away")
    next_swing = compute_next_goal_swing(engine, query_result, home_team, away_team, knockout_config)

    points: list[CasterTalkingPoint] = []

    # 1. Exact Scoreline Forecast Cue (Dixon-Coles Bivariate Projection)
    sp = query_result.scoreline_prediction
    if sp is not None:
        top3_str = ", ".join(f"{s.score} ({s.probability * 100:.1f}%)" for s in sp.top_5_scores[:3])
        points.append(
            CasterTalkingPoint(
                id="tp-exact-score",
                category="scoreline",
                priority=1,
                badge_vi="DỰ BÁO TỈ SỐ",
                badge_en="EXACT SCORELINE",
                headline_vi=(
                    f"Tỉ số chung cuộc khả dĩ #1: {sp.most_likely_score.score} ({sp.most_likely_score.probability * 100:.1f}%) · "
                    f"Bàn thắng kỳ vọng cuối trận {sp.projected_final_goals.home:.2f}–{sp.projected_final_goals.away:.2f}"
                ),
                headline_en=(
                    f"#1 Most Likely Final Score: {sp.most_likely_score.score} ({sp.most_likely_score.probability * 100:.1f}%) · "
                    f"Projected Final Goals {sp.projected_final_goals.home:.2f}–{sp.projected_final_goals.away:.2f}"
                ),
                script_vi=(
                    f"Theo ma trận Dixon-Coles trực tiếp ở phút {now}, 3 tỉ số chung cuộc có xác suất cao nhất hiện là "
                    f"{top3_str}, với tổng bàn thắng kỳ vọng cả trận {sp.projected_final_goals.home:.2f} – {sp.projected_final_goals.away:.2f}."
                ),
                script_en=(
                    f"At minute {now}, our live bivariate Dixon-Coles distribution projects the top 3 final scorelines as "
                    f"{top3_str}, with expected full-time goals of {sp.projected_final_goals.home:.2f} – {sp.projected_final_goals.away:.2f}."
                ),
                metric_highlight=f"{sp.most_likely_score.score} ({sp.most_likely_score.probability * 100:.0f}%)",
            )
        )

    # 2. Next-Goal Live On-Air Cue
    if not finished:
        points.append(
            CasterTalkingPoint(
                id="tp-next-goal",
                category="next_goal",
                priority=1,
                badge_vi="BÀN KẾ TIẾP",
                badge_en="NEXT GOAL CUE",
                headline_vi=f"Đòn bẩy bàn tiếp theo ở phút {now}: {home_short} +{next_swing.home_goal_swing_pct:.0f}% / {away_short} +{next_swing.away_goal_swing_pct:.0f}%",
                headline_en=f"Next-goal leverage at {now}: {home_short} +{next_swing.home_goal_swing_pct:.0f}% / {away_short} +{next_swing.away_goal_swing_pct:.0f}%",
                script_vi=next_swing.summary_vi,
                script_en=next_swing.summary_en,
                metric_highlight=f"10' Goal {goal_threat.next_10m * 100:.0f}%",
            )
        )

    # 3. Biggest Turning Point / Breaking Moment (if any event occurred)
    if markers:
        # the larger of the two sides' changes: a late equaliser may leave the home side's chance almost as it was
        def swing(m: EventTimelineMarker) -> float:
            return max(abs(m.home_win_swing), abs(m.away_win_swing))

        biggest = max(markers, key=swing)
        ev_m = event_minute_label(
            biggest.event.id, biggest.event.minute + biggest.event.added_minute, engine.total_minutes
        )
        actor = biggest.event.player or (home_team if biggest.event.team == "home" else away_team)
        swing_abs = swing(biggest) * 100.0
        ev_vi = "thẻ đỏ" if biggest.event.type == "red_card" else "bàn thắng"
        ev_en = "red card" if biggest.event.type == "red_card" else "goal"
        points.append(
            CasterTalkingPoint(
                id="tp-turning-point",
                category="breaking",
                priority=1,
                badge_vi="BƯỚC NGOẶT",
                badge_en="TURNING POINT",
                headline_vi=f"Phút {ev_m} ({actor}): Bước ngoặt làm xoay chuyển {swing_abs:.1f}% cán cân trận đấu",
                headline_en=f"{ev_m} ({actor}): The {ev_en} that swung the match by {swing_abs:.1f}%",
                script_vi=(
                    f"Tình huống {ev_vi} của {actor} ở phút {ev_m} là khoảnh khắc lớn nhất tính đến lúc này, "
                    f"tạo cú đảo chiều {swing_abs:.1f}% xác suất chiến thắng."
                ),
                script_en=(
                    f"{actor}'s {ev_m} {ev_en} remains the defining moment of the match, triggering a massive "
                    f"{swing_abs:.1f}% swing in live win probability."
                ),
                metric_highlight=f"Δ {swing_abs:.1f}%",
            )
        )

    # 4. Knockout / Extra Time / 5-Taker Penalties Storyline
    if knockout.enabled:
        agg_str = f"{knockout.aggregate_home}–{knockout.aggregate_away}" if knockout.is_two_leg else score_text
        pen_note_vi = ""
        pen_note_en = ""
        if knockout.shootout_detail and knockout.shootout_detail.home_takers:
            sd = knockout.shootout_detail
            pen_note_vi = f" Nếu vào luân lưu 5 lượt sút, {home_short} thắng {sd.home_shootout_win_prob * 100:.0f}% vs {away_short} {sd.away_shootout_win_prob * 100:.0f}%."
            pen_note_en = f" In a 5-taker shootout, {home_short} hold a {sd.home_shootout_win_prob * 100:.0f}% vs {sd.away_shootout_win_prob * 100:.0f}% edge."
        points.append(
            CasterTalkingPoint(
                id="tp-knockout",
                category="knockout",
                priority=1,
                badge_vi="LOẠI TRỰC TIẾP",
                badge_en="KNOCKOUT",
                headline_vi=f"Tổng tỉ số {agg_str}: {knockout.extra_time_prob * 100:.0f}% đá Hiệp phụ · {knockout.penalties_prob * 100:.0f}% Luân lưu",
                headline_en=f"Aggregate {agg_str}: {knockout.extra_time_prob * 100:.0f}% Extra Time · {knockout.penalties_prob * 100:.0f}% Penalties",
                script_vi=(
                    f"Với tổng tỉ số {agg_str} ở phút {now}, mô hình định lượng tính toán {home_team} có "
                    f"{knockout.home_qualify_prob * 100:.1f}% đi tiếp so với {knockout.away_qualify_prob * 100:.1f}% của {away_team}, "
                    f"trong đó khả năng kéo vào hiệp phụ là {knockout.extra_time_prob * 100:.0f}%.{pen_note_vi}"
                ),
                script_en=(
                    f"At {now}, with the tie at {agg_str}, {home_team} hold a "
                    f"{knockout.home_qualify_prob * 100:.1f}% chance to advance vs {knockout.away_qualify_prob * 100:.1f}% for {away_team}, "
                    f"with a {knockout.extra_time_prob * 100:.0f}% chance of Extra Time.{pen_note_en}"
                ),
                metric_highlight=f"ET {knockout.extra_time_prob * 100:.0f}%",
            )
        )

    # 5. Finishing Clinicality vs xG Discrepancy (nothing to say when the feed has no xG)
    if has_xg:
        points.append(
            CasterTalkingPoint(
                id="tp-finishing",
                category="finishing",
                priority=2,
                badge_vi="CHẤT LƯỢNG xG",
                badge_en="xG VS GOALS",
                headline_vi=f"xG {live_stats.home_xg:.2f} – {live_stats.away_xg:.2f} | Sắc bén: {home_short} {home_finishing.finishing_delta:+.2f} vs {away_short} {away_finishing.finishing_delta:+.2f}",
                headline_en=f"xG {live_stats.home_xg:.2f} – {live_stats.away_xg:.2f} | Finishing: {home_short} {home_finishing.finishing_delta:+.2f} vs {away_short} {away_finishing.finishing_delta:+.2f}",
                script_vi=(
                    f"{home_team} đã tạo ra {live_stats.home_xg:.2f} xG từ {live_stats.home_shots} cú sút "
                    f"(hiệu suất {home_finishing.finishing_delta:+.2f}), trong khi {away_team} có {live_stats.away_xg:.2f} xG "
                    f"từ {live_stats.away_shots} pha dứt điểm ({away_finishing.finishing_delta:+.2f})."
                ),
                script_en=(
                    f"{home_team} have produced {live_stats.home_xg:.2f} xG from {live_stats.home_shots} shots "
                    f"({home_finishing.finishing_delta:+.2f} finishing delta), compared to {live_stats.away_xg:.2f} xG "
                    f"on {live_stats.away_shots} shots for {away_team} ({away_finishing.finishing_delta:+.2f})."
                ),
                metric_highlight=f"{live_stats.home_xg:.2f}–{live_stats.away_xg:.2f} xG",
            )
        )

    # 6. Live Tactical Momentum & Bayesian Pressure
    if not finished:
        points.append(
            CasterTalkingPoint(
                id="tp-momentum",
                category="momentum",
                priority=2,
                badge_vi="ÁP LỰC SÂN",
                badge_en="LIVE PRESSURE",
                headline_vi=f"Cường độ thực tế: {home_short} ×{bayesian.multiplier_home:.2f} vs {away_short} ×{bayesian.multiplier_away:.2f} · Nguy cơ bàn 10' tới {goal_threat.next_10m * 100:.0f}%",
                headline_en=f"Live Attack Pace: {home_short} ×{bayesian.multiplier_home:.2f} vs {away_short} ×{bayesian.multiplier_away:.2f} · 10' Goal Threat {goal_threat.next_10m * 100:.0f}%",
                script_vi=f"{bayesian.signal_summary_vi} Xác suất có ít nhất 1 bàn trong 10 phút tới đang là {goal_threat.next_10m * 100:.1f}%.",
                script_en=f"{bayesian.signal_summary_en} There is a {goal_threat.next_10m * 100:.1f}% chance of a goal inside the next 10 minutes.",
                metric_highlight=f"×{max(bayesian.multiplier_home, bayesian.multiplier_away):.2f}",
            )
        )

    # 7. Coach's Sideline Callout (with the danger zone when the feed gives shot positions)
    zone_vi = f" Điểm tấn công nguy hiểm nhất của {home_team} đang nằm ở {zone_h.label_vi.lower()}." if zone_h else ""
    zone_en = f" {home_team}'s primary shot threat is concentrated in the {zone_h.label_en.lower()}." if zone_h else ""
    points.append(
        CasterTalkingPoint(
            id="tp-coach-call",
            category="coach_call",
            priority=3,
            badge_vi="GÓC NHÌN HLV",
            badge_en="COACH CALL",
            headline_vi=coach_lab.headline_call_vi,
            headline_en=coach_lab.headline_call_en,
            script_vi=f"Từ góc độ băng ghế chỉ đạo, {coach_lab.headline_call_vi}{zone_vi}",
            script_en=f"From the touchline, {coach_lab.headline_call_en}{zone_en}",
            metric_highlight=_best_swap_gain(coach_lab),
        )
    )

    # 8. Broadcast MVP (WPA Leader)
    if mvp is not None:
        mvp_team = home_team if mvp.team == "home" else away_team
        # a player's shots are only known when the feed lists single shots
        listed = zone_h is not None or zone_a is not None
        shots_vi = f", {mvp.shots} cú sút, {mvp.xg:.2f} xG" if listed else ""
        shots_en = f", {mvp.shots} shots, {mvp.xg:.2f} xG" if listed else ""
        points.append(
            CasterTalkingPoint(
                id="tp-mvp",
                category="mvp",
                priority=3,
                badge_vi="CẦU THỦ WPA #1",
                badge_en="BROADCAST MVP",
                headline_vi=f"MVP tác động xác suất: {mvp.player} ({mvp_team}) — {mvp.total_wpa * 100:+.1f}% WPA",
                headline_en=f"Probability MVP: {mvp.player} ({mvp_team}) — {mvp.total_wpa * 100:+.1f}% WPA",
                script_vi=(
                    f"{mvp.player} đang dẫn đầu chỉ số Win-Probability Added với {mvp.total_wpa * 100:+.1f}% "
                    f"({mvp.goals} bàn{shots_vi})."
                ),
                script_en=(
                    f"{mvp.player} leads the match in Win-Probability Added at {mvp.total_wpa * 100:+.1f}% "
                    f"({mvp.goals}G{shots_en})."
                ),
                metric_highlight=f"{mvp.total_wpa * 100:+.1f}% WPA",
            )
        )

    top_sub = coach_lab.substitutions[0] if coach_lab.substitutions else None
    sc_line_vi = (
        f"- **Dự báo tỉ số chính xác #1**: **{sp.most_likely_score.score}** ({sp.most_likely_score.probability * 100:.1f}%) · Kỳ vọng chung cuộc `{sp.projected_final_goals.home:.2f} – {sp.projected_final_goals.away:.2f}`"
        if sp is not None
        else ""
    )
    sc_line_en = (
        f"- **#1 Exact Scoreline Forecast**: **{sp.most_likely_score.score}** ({sp.most_likely_score.probability * 100:.1f}%) · Projected FT Goals `{sp.projected_final_goals.home:.2f} – {sp.projected_final_goals.away:.2f}`"
        if sp is not None
        else ""
    )

    xg_line = f"{home_team} `{live_stats.home_xg:.2f} xG` ({home_finishing.finishing_delta:+.2f}) vs {away_team} `{live_stats.away_xg:.2f} xG` ({away_finishing.finishing_delta:+.2f})"

    briefing_vi = "\n".join(
        [
            f"# Báo Cáo Chiến Thuật & Bình Luận Trực Tiếp — {home_team} {score_text} {away_team} ({now})",
            "",
            "## 1. Dự Báo Tỉ Số & Áp Lực Xác Suất",
            f"- **Xác suất kết quả**: {home_team} **{query_result.probabilities.home_win * 100:.1f}%** · Hòa **{query_result.probabilities.draw * 100:.1f}%** · {away_team} **{query_result.probabilities.away_win * 100:.1f}%**",
            sc_line_vi,
            f"- **xG & Dứt điểm**: {xg_line if has_xg else 'nguồn dữ liệu này không có xG'}",
            *([] if finished else [f"- **Nguy cơ có bàn trong 10' tới**: **{goal_threat.next_10m * 100:.1f}%** ({home_short} thủng lưới: {goal_threat.home_concede_10m * 100:.1f}% · {away_short} thủng lưới: {goal_threat.away_concede_10m * 100:.1f}%)"]),
            *([] if finished else [f"- **Cập nhật Bayesian**: {bayesian.signal_summary_vi}"]),
            "",
            "## 2. Khuyến Nghị Cho Huấn Luyện Viên",
            f"- **Khuyến nghị HLV**: {coach_lab.headline_call_vi}",
            f"- **Thay người thực tế tốt nhất**: {top_sub.label_vi} ({top_sub.summary_vi})" if top_sub else "- Chưa có đề xuất thay người.",
            f"- **Vùng nguy hiểm chủ lực**: {home_team} → {zone_h.label_vi if zone_h else 'không có vị trí cú sút'} | {away_team} → {zone_a.label_vi if zone_a else 'không có vị trí cú sút'}",
            "",
            "## 3. Điểm Nhấn Cho Bình Luận Viên",
            *([] if finished else [f"- **Bàn thắng kế tiếp**: {next_swing.summary_vi}"]),
            f"- **Cầu thủ MVP (WPA)**: {mvp.player} ({mvp.total_wpa * 100:+.1f}% WPA)" if mvp else "- Chưa có MVP nổi bật.",
        ]
    )

    briefing_en = "\n".join(
        [
            f"# Live Coaching & Broadcast Tactical Briefing — {home_team} {score_text} {away_team} ({now})",
            "",
            "## 1. Exact Scoreline & Probability Snapshot",
            f"- **Match Outlook**: {home_team} **{query_result.probabilities.home_win * 100:.1f}%** · Draw **{query_result.probabilities.draw * 100:.1f}%** · {away_team} **{query_result.probabilities.away_win * 100:.1f}%**",
            sc_line_en,
            f"- **xG & Finishing**: {xg_line if has_xg else 'this feed has no xG'}",
            *([] if finished else [f"- **Next-10' Goal Threat**: **{goal_threat.next_10m * 100:.1f}%** ({home_short} concede risk: {goal_threat.home_concede_10m * 100:.1f}% · {away_short} concede risk: {goal_threat.away_concede_10m * 100:.1f}%)"]),
            *([] if finished else [f"- **Bayesian Tempo Read**: {bayesian.signal_summary_en}"]),
            "",
            "## 2. Sideline Coaching Recommendations",
            f"- **Coach Call**: {coach_lab.headline_call_en}",
            f"- **Top Roster Sub Swap**: {top_sub.label_en} ({top_sub.summary_en})" if top_sub else "- No substitution lift.",
            f"- **Primary Threat Zones**: {home_team} → {zone_h.label_en if zone_h else 'no shot positions'} | {away_team} → {zone_a.label_en if zone_a else 'no shot positions'}",
            "",
            "## 3. Live Commentary Talking Points",
            *([] if finished else [f"- **Next-Goal Leverage**: {next_swing.summary_en}"]),
            f"- **Broadcast MVP (WPA)**: {mvp.player} ({mvp.total_wpa * 100:+.1f}% WPA)" if mvp else "- No clear MVP yet.",
        ]
    )

    return BroadcastCasterDeskResponse(
        match_id=match_id,
        minute=round(query_result.minute, 1),
        home_team=home_team,
        away_team=away_team,
        home_short=home_short,
        away_short=away_short,
        score_text=score_text,
        next_goal_swing=next_swing,
        talking_points=points,
        briefing_markdown_vi=briefing_vi,
        briefing_markdown_en=briefing_en,
    )

"""Bilingual (Vietnamese & English) analytical commentary generator for What-If Simulator."""

from __future__ import annotations

from app.engine.momentum import format_minute_label
from app.schemas.match_schema import MatchProbabilities, TrajectoryQueryResult
from app.schemas.whatif_schema import InverseThresholdSolution, ScenarioSpec


def _fmt_pct(val: float) -> str:
    return f"{val * 100.0:.1f}%"


def _fmt_delta(val: float) -> str:
    pct = val * 100.0
    sign = "+" if pct >= 0.0 else ""
    return f"{sign}{pct:.1f}%"


def generate_bilingual_response(
    scenario: ScenarioSpec,
    baseline: TrajectoryQueryResult,
    counterfactual: TrajectoryQueryResult,
    deltas: MatchProbabilities,
    home_team: str,
    away_team: str,
    regular_minutes: int = 90,
    survival_probability: float | None = None,
    inverse_solution: InverseThresholdSolution | None = None,
) -> tuple[str, str]:
    """Generate crisp, broadcast-grade data analyst commentary in both Vietnamese and English."""
    t_lbl = format_minute_label(scenario.target_minute, regular_minutes)
    b_lbl = format_minute_label(scenario.baseline_minute, regular_minutes)
    sim_score = f"{counterfactual.state.home_goals}–{counterfactual.state.away_goals}"
    base_score = f"{baseline.state.home_goals}–{baseline.state.away_goals}"

    p_h0, p_d0, p_a0 = (
        baseline.probabilities.home_win,
        baseline.probabilities.draw,
        baseline.probabilities.away_win,
    )
    p_h1, p_d1, p_a1 = (
        counterfactual.probabilities.home_win,
        counterfactual.probabilities.draw,
        counterfactual.probabilities.away_win,
    )
    top1 = counterfactual.top_exact_scores[0] if counterfactual.top_exact_scores else None
    top_vi = (
        f" Tỉ số chung cuộc sáng nhất trên bảng nhiệt 11×11 lúc đó là **{top1.score}** (**{_fmt_pct(top1.probability)}**)."
        if top1
        else ""
    )
    top_en = (
        f" The most likely full-time score on the 11×11 matrix becomes **{top1.score}** (**{_fmt_pct(top1.probability)}**)."
        if top1
        else ""
    )

    # 1. Inverse Goals Solution
    if scenario.intent_type == "inverse_goals" and inverse_solution is not None:
        team_name = home_team if inverse_solution.team == "home" else away_team
        thresh_str = _fmt_pct(inverse_solution.threshold)
        achieved_str = _fmt_pct(inverse_solution.achieved_probability)
        g_req = inverse_solution.required_additional_goals or 0
        if not inverse_solution.achievable:
            vi = (
                f"Ngay cả khi **{team_name}** ghi thêm nhiều bàn ở phút **{t_lbl}**, ngưỡng **{thresh_str}** "
                f"là rất khắc nghiệt (đạt tối đa **{achieved_str}** trong phạm vi giả lập)."
            )
            en = (
                f"Even with multiple additional goals by **{t_lbl}**, **{team_name}** peaks at "
                f"**{achieved_str}** against the **{thresh_str}** target."
            )
            return vi, en
        if g_req == 0:
            vi = (
                f"Ở phút **{t_lbl}** với tỉ số hiện tại **{sim_score}**, **{team_name}** đã đạt sẵn "
                f"**{achieved_str}** (vượt mốc **{thresh_str}**) mà không cần ghi thêm bàn nào!"
            )
            en = (
                f"At **{t_lbl}** with the current **{sim_score}** scoreline, **{team_name}** already stands at "
                f"**{achieved_str}** (above **{thresh_str}**) with **0** additional goals needed!"
            )
            return vi, en
        vi = (
            f"Để vượt mốc **{thresh_str}** trước phút **{t_lbl}**, **{team_name}** cần ghi thêm tối thiểu "
            f"**{g_req} bàn** (đưa tỉ số lên **{sim_score}**), đẩy xác suất thắng từ "
            f"**{_fmt_pct(p_h0 if inverse_solution.team == 'home' else p_a0)}** vọt lên **{achieved_str}** "
            f"(**{_fmt_delta(deltas.home_win if inverse_solution.team == 'home' else deltas.away_win)}**).{top_vi}"
        )
        en = (
            f"To surpass **{thresh_str}** by **{t_lbl}**, **{team_name}** needs at least "
            f"**+{g_req} goal{'s' if g_req > 1 else ''}** (score **{sim_score}**), lifting win probability from "
            f"**{_fmt_pct(p_h0 if inverse_solution.team == 'home' else p_a0)}** to **{achieved_str}** "
            f"(**{_fmt_delta(deltas.home_win if inverse_solution.team == 'home' else deltas.away_win)}**).{top_en}"
        )
        return vi, en

    # 2. Inverse Minute Solution
    if scenario.intent_type == "inverse_minute" and inverse_solution is not None:
        team_name = home_team if inverse_solution.team == "home" else away_team
        thresh_str = _fmt_pct(inverse_solution.threshold)
        achieved_str = _fmt_pct(inverse_solution.achieved_probability)
        surv_vi = (
            f" Xác suất giữ sạch lưới tới thời điểm đó là **{_fmt_pct(survival_probability)}**."
            if survival_probability is not None
            else ""
        )
        surv_en = (
            f" Probability of zero goals occurring before then is **{_fmt_pct(survival_probability)}**."
            if survival_probability is not None
            else ""
        )
        if inverse_solution.achievable and inverse_solution.required_minute is not None:
            req_lbl = format_minute_label(inverse_solution.required_minute, regular_minutes)
            vi = (
                f"Nếu bảo toàn tỉ số **{sim_score}** đến phút **{req_lbl}**, xác suất thắng của **{team_name}** "
                f"sẽ chạm **{achieved_str}** (vượt ngưỡng **{thresh_str}**).{surv_vi}"
            )
            en = (
                f"Holding the **{sim_score}** scoreline until **{req_lbl}** pushes **{team_name}**'s win probability "
                f"to **{achieved_str}** (crossing **{thresh_str}**).{surv_en}"
            )
            return vi, en
        vi = (
            f"Với tỉ số **{sim_score}** hiện tại (đang hòa hoặc bị dẫn), việc chỉ giữ nguyên tỉ số không thể đưa "
            f"**{team_name}** vượt mốc **{thresh_str}** — đội bóng bắt buộc phải ghi thêm bàn!"
        )
        en = (
            f"With the score at **{sim_score}**, merely holding the scoreline cannot push **{team_name}** above "
            f"**{thresh_str}** — at least one goal is required."
        )
        return vi, en

    # 3. Hold Score Scenario (with Survival Probability)
    if scenario.intent_type == "hold_score":
        surv_clause_vi = (
            f" Xác suất để tỉ số **{sim_score}** thực sự được giữ nguyên từ **{b_lbl}** đến **{t_lbl}** "
            f"(không đội nào ghi bàn) là **{_fmt_pct(survival_probability)}**."
            if survival_probability is not None
            else ""
        )
        surv_clause_en = (
            f" Conditional probability that **{sim_score}** holds from **{b_lbl}** to **{t_lbl}** "
            f"with zero goals is **{_fmt_pct(survival_probability)}**."
            if survival_probability is not None
            else ""
        )
        vi = (
            f"Nếu giữ nguyên tỉ số **{sim_score}** từ phút **{b_lbl}** đến phút **{t_lbl}**: "
            f"**{home_team}** chuyển từ **{_fmt_pct(p_h0)} → {_fmt_pct(p_h1)}** (**{_fmt_delta(deltas.home_win)}**), "
            f"cửa **Hòa** từ **{_fmt_pct(p_d0)} → {_fmt_pct(p_d1)}** (**{_fmt_delta(deltas.draw)}**), "
            f"và **{away_team}** từ **{_fmt_pct(p_a0)} → {_fmt_pct(p_a1)}** (**{_fmt_delta(deltas.away_win)}**)."
            f"{surv_clause_vi}{top_vi}"
        )
        en = (
            f"If the **{sim_score}** scoreline holds from **{b_lbl}** to **{t_lbl}**: "
            f"**{home_team}** shifts **{_fmt_pct(p_h0)} → {_fmt_pct(p_h1)}** (**{_fmt_delta(deltas.home_win)}**), "
            f"**Draw** shifts **{_fmt_pct(p_d0)} → {_fmt_pct(p_d1)}** (**{_fmt_delta(deltas.draw)}**), "
            f"and **{away_team}** shifts **{_fmt_pct(p_a0)} → {_fmt_pct(p_a1)}** (**{_fmt_delta(deltas.away_win)}**)."
            f"{surv_clause_en}{top_en}"
        )
        return vi, en

    # 4. Equalizer / Score Change / Red Card / Compound / Slider Scenarios
    red_note_vi = ""
    red_note_en = ""
    dh_red = counterfactual.state.home_reds - baseline.state.home_reds
    da_red = counterfactual.state.away_reds - baseline.state.away_reds
    if dh_red > 0 or da_red > 0:
        parts_vi = []
        parts_en = []
        if dh_red > 0:
            parts_vi.append(f"{home_team} nhận +{dh_red} thẻ đỏ 🟥")
            parts_en.append(f"{home_team} +{dh_red} red card 🟥")
        if da_red > 0:
            parts_vi.append(f"{away_team} nhận +{da_red} thẻ đỏ 🟥")
            parts_en.append(f"{away_team} +{da_red} red card 🟥")
        red_note_vi = f" kèm biến cố **{' & '.join(parts_vi)}**"
        red_note_en = f" with **{' & '.join(parts_en)}**"

    score_transition_vi = (
        f"tỉ số chuyển từ **{base_score} → {sim_score}**" if sim_score != base_score else f"tỉ số **{sim_score}**"
    )
    score_transition_en = (
        f"score shifts **{base_score} → {sim_score}**" if sim_score != base_score else f"score **{sim_score}**"
    )

    vi = (
        f"Ở kịch bản phút **{t_lbl}** ({score_transition_vi}{red_note_vi}), cán cân xác suất đảo chiều rõ rệt: "
        f"**{home_team} thắng** từ **{_fmt_pct(p_h0)} → {_fmt_pct(p_h1)}** (**{_fmt_delta(deltas.home_win)}**), "
        f"**Hòa** từ **{_fmt_pct(p_d0)} → {_fmt_pct(p_d1)}** (**{_fmt_delta(deltas.draw)}**), "
        f"và **{away_team} thắng** từ **{_fmt_pct(p_a0)} → {_fmt_pct(p_a1)}** (**{_fmt_delta(deltas.away_win)}**)."
        f"{top_vi}"
    )
    en = (
        f"At **{t_lbl}** ({score_transition_en}{red_note_en}), the win-probability balance swings sharply: "
        f"**{home_team} win** moves **{_fmt_pct(p_h0)} → {_fmt_pct(p_h1)}** (**{_fmt_delta(deltas.home_win)}**), "
        f"**Draw** moves **{_fmt_pct(p_d0)} → {_fmt_pct(p_d1)}** (**{_fmt_delta(deltas.draw)}**), "
        f"and **{away_team} win** moves **{_fmt_pct(p_a0)} → {_fmt_pct(p_a1)}** (**{_fmt_delta(deltas.away_win)}**)."
        f"{top_en}"
    )
    return vi, en

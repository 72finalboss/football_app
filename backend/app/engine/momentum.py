"""Live Probability Ribbon (0' -> 90'+), Event Swing Markers, and What-If Ghost Trajectories."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import (
    EventTimelineMarker,
    MatchEvent,
    MatchStateSnapshot,
    RibbonPoint,
)


def format_minute_label(minute: float, regular_minutes: int = 90) -> str:
    """Format match minute (e.g., 65 -> \"65'\", 93 -> \"90+3'\")."""
    m = int(round(minute))
    if m <= regular_minutes:
        return f"{m}'"
    return f"{regular_minutes}+{m - regular_minutes}'"


def event_minute_label(event_id: str, minute: float, regular_minutes: int = 90) -> str:
    """A goal, card or shot's minute as match reports give it. StatsBomb times it on the clock (22:24 is 22.4) while
    reports name the minute being played (23'); feeds already send the report's minute."""
    return format_minute_label(math.ceil(minute) if event_id.startswith("sb-") else minute, regular_minutes)


def build_ribbon_and_markers(
    engine: TrajectoryEngine,
    current_minute: float,
    home_team: str,
    away_team: str,
    added_time: int = 0,
    current_override: MatchStateSnapshot | None = None,
    view_at: Callable[[float], dict[str, Any]] | None = None,
) -> tuple[list[RibbonPoint], list[EventTimelineMarker]]:
    """
    Generate minute-by-minute Live Probability Ribbon from 0' -> current_minute,
    inserting exact pre-event / post-event vertical jump points for every Goal and Red Card.

    `view_at(t)` gives the `engine.query` arguments (match length, stoppage, live statistics) known at minute t, so
    each past point shows what the model said then, not a past minute re-read with what is known now; without it
    every point uses the engine's statistics and length and `added_time`.
    """
    end_min = max(0.0, current_minute)

    views: dict[float, dict[str, Any]] = {}

    def view(t: float) -> dict[str, Any]:
        if view_at is None:
            return {"added_time": added_time}
        hit = views.get(t)
        if hit is None:
            hit = views[t] = view_at(t)
        return hit

    def label(t: float) -> str:
        return format_minute_label(t, int(view(t).get("total_minutes") or engine.total_minutes))

    sorted_events: list[MatchEvent] = [
        ev
        for ev in sorted(engine.events, key=lambda e: e.minute + e.added_minute)
        if (ev.minute + ev.added_minute) <= end_min + 1e-9
    ]

    # Collect integer minutes plus event timestamps
    sample_minutes = set(range(0, int(end_min) + 1))
    sample_minutes.add(round(end_min, 2))
    event_by_minute: dict[float, list[MatchEvent]] = {}
    for ev in sorted_events:
        ev_t = round(ev.minute + ev.added_minute, 2)
        event_by_minute.setdefault(ev_t, []).append(ev)
        sample_minutes.add(ev_t)

    ribbon: list[RibbonPoint] = []
    markers: list[EventTimelineMarker] = []

    running_h_goals = 0
    running_a_goals = 0
    running_h_reds = 0
    running_a_reds = 0

    for t in sorted(sample_minutes):
        evs_here = event_by_minute.get(round(t, 2), [])
        if not evs_here:
            # Apply final override at current_minute when custom match started mid-game without event list
            if current_override is not None and abs(t - end_min) <= 1e-6 and not sorted_events:
                running_h_goals = current_override.home_goals
                running_a_goals = current_override.away_goals
                running_h_reds = current_override.home_reds
                running_a_reds = current_override.away_reds

            q = engine.query(
                minute=t,
                home_goals=running_h_goals,
                away_goals=running_a_goals,
                home_reds=running_h_reds,
                away_reds=running_a_reds,
                **view(t),
            )
            ribbon.append(
                RibbonPoint(
                    minute=round(t, 2),
                    label=label(t),
                    home_win=q.probabilities.home_win,
                    draw=q.probabilities.draw,
                    away_win=q.probabilities.away_win,
                    home_goals=running_h_goals,
                    away_goals=running_a_goals,
                    home_reds=running_h_reds,
                    away_reds=running_a_reds,
                )
            )
            continue

        # Pre-event point (creates crisp vertical jump on Ribbon chart)
        q_before = engine.query(
            minute=t,
            home_goals=running_h_goals,
            away_goals=running_a_goals,
            home_reds=running_h_reds,
            away_reds=running_a_reds,
            **view(t),
        )
        ribbon.append(
            RibbonPoint(
                minute=round(max(0.0, t - 0.01), 2),
                label=label(t),
                home_win=q_before.probabilities.home_win,
                draw=q_before.probabilities.draw,
                away_win=q_before.probabilities.away_win,
                home_goals=running_h_goals,
                away_goals=running_a_goals,
                home_reds=running_h_reds,
                away_reds=running_a_reds,
            )
        )

        for ev in evs_here:
            step_before = engine.query(
                minute=t,
                home_goals=running_h_goals,
                away_goals=running_a_goals,
                home_reds=running_h_reds,
                away_reds=running_a_reds,
                **view(t),
            )
            if ev.type == "goal":
                if ev.team == "home":
                    running_h_goals += 1
                else:
                    running_a_goals += 1
            elif ev.type == "red_card":
                if ev.team == "home":
                    running_h_reds += 1
                else:
                    running_a_reds += 1

            step_after = engine.query(
                minute=t,
                home_goals=running_h_goals,
                away_goals=running_a_goals,
                home_reds=running_h_reds,
                away_reds=running_a_reds,
                **view(t),
            )

            h_swing = round(
                step_after.probabilities.home_win - step_before.probabilities.home_win,
                6,
            )
            a_swing = round(
                step_after.probabilities.away_win - step_before.probabilities.away_win,
                6,
            )
            score_str = f"{running_h_goals}-{running_a_goals}"
            min_lbl = event_minute_label(ev.id, t, int(view(t).get("total_minutes") or engine.total_minutes))
            team_name = home_team if ev.team == "home" else away_team
            player_str = f" {ev.player}" if ev.player else f" ({team_name})"
            icon = "⚽" if ev.type == "goal" else "🟥"

            if ev.team == "home":
                b_pct = step_before.probabilities.home_win * 100
                a_pct = step_after.probabilities.home_win * 100
                delta_pct = h_swing * 100
                sign = "+" if delta_pct >= 0 else ""
                summary_vi = (
                    f"{min_lbl} {icon}{player_str} ({score_str}) — "
                    f"Xác suất {home_team} thắng: {b_pct:.1f}% → {a_pct:.1f}% ({sign}{delta_pct:.1f}%)"
                )
                summary_en = (
                    f"{min_lbl} {icon}{player_str} ({score_str}) — "
                    f"{home_team} win prob: {b_pct:.1f}% → {a_pct:.1f}% ({sign}{delta_pct:.1f}%)"
                )
            else:
                b_pct = step_before.probabilities.away_win * 100
                a_pct = step_after.probabilities.away_win * 100
                delta_pct = a_swing * 100
                sign = "+" if delta_pct >= 0 else ""
                summary_vi = (
                    f"{min_lbl} {icon}{player_str} ({score_str}) — "
                    f"Xác suất {away_team} thắng: {b_pct:.1f}% → {a_pct:.1f}% ({sign}{delta_pct:.1f}%)"
                )
                summary_en = (
                    f"{min_lbl} {icon}{player_str} ({score_str}) — "
                    f"{away_team} win prob: {b_pct:.1f}% → {a_pct:.1f}% ({sign}{delta_pct:.1f}%)"
                )

            markers.append(
                EventTimelineMarker(
                    event=ev,
                    score_after=score_str,
                    prob_before=step_before.probabilities,
                    prob_after=step_after.probabilities,
                    home_win_swing=h_swing,
                    away_win_swing=a_swing,
                    summary_vi=summary_vi,
                    summary_en=summary_en,
                )
            )

        q_after = engine.query(
            minute=t,
            home_goals=running_h_goals,
            away_goals=running_a_goals,
            home_reds=running_h_reds,
            away_reds=running_a_reds,
            **view(t),
        )
        ribbon.append(
            RibbonPoint(
                minute=round(t, 2),
                label=label(t),
                home_win=q_after.probabilities.home_win,
                draw=q_after.probabilities.draw,
                away_win=q_after.probabilities.away_win,
                home_goals=running_h_goals,
                away_goals=running_a_goals,
                home_reds=running_h_reds,
                away_reds=running_a_reds,
                event_id=evs_here[-1].id,
                is_post_event=True,
            )
        )

    return ribbon, markers


def build_ghost_ribbon(
    engine: TrajectoryEngine,
    current_minute: float,
    current_state: MatchStateSnapshot,
    target_minute: float,
    target_state: MatchStateSnapshot,
    added_time: int = 0,
) -> list[RibbonPoint]:
    """
    Build the counterfactual What-If Ghost Trajectory from `min(current_minute, target_minute)`
    through `target_minute` to full time `T = 90 + added_time`.
    """
    full_end = float(engine.total_minutes + max(0, added_time))
    start_m = max(0.0, min(current_minute, target_minute))
    sim_m = max(0.0, min(full_end, target_minute))

    ghost: list[RibbonPoint] = []

    # Segment 1: current_minute -> target_minute holding current_state (if target_minute > current_minute)
    if sim_m > current_minute + 0.5:
        m = current_minute
        while m < sim_m - 0.05:
            q = engine.query(
                minute=m,
                home_goals=current_state.home_goals,
                away_goals=current_state.away_goals,
                home_reds=current_state.home_reds,
                away_reds=current_state.away_reds,
                added_time=added_time,
            )
            ghost.append(
                RibbonPoint(
                    minute=round(m, 2),
                    label=format_minute_label(m, engine.total_minutes),
                    home_win=q.probabilities.home_win,
                    draw=q.probabilities.draw,
                    away_win=q.probabilities.away_win,
                    home_goals=current_state.home_goals,
                    away_goals=current_state.away_goals,
                    home_reds=current_state.home_reds,
                    away_reds=current_state.away_reds,
                )
            )
            m += 1.0

        # Pre-jump point right before target_minute if state changes
        if target_state != current_state:
            q_pre = engine.query(
                minute=sim_m,
                home_goals=current_state.home_goals,
                away_goals=current_state.away_goals,
                home_reds=current_state.home_reds,
                away_reds=current_state.away_reds,
                added_time=added_time,
            )
            ghost.append(
                RibbonPoint(
                    minute=round(max(start_m, sim_m - 0.01), 2),
                    label=format_minute_label(sim_m, engine.total_minutes),
                    home_win=q_pre.probabilities.home_win,
                    draw=q_pre.probabilities.draw,
                    away_win=q_pre.probabilities.away_win,
                    home_goals=current_state.home_goals,
                    away_goals=current_state.away_goals,
                    home_reds=current_state.home_reds,
                    away_reds=current_state.away_reds,
                )
            )

    # Segment 2: target_minute -> full_end under counterfactual target_state
    post_minutes = sorted(
        {round(sim_m, 2), round(full_end, 2)} | {float(k) for k in range(int(sim_m) + 1, int(full_end) + 1, 2)}
    )
    for idx, m in enumerate(post_minutes):
        q_post = engine.query(
            minute=m,
            home_goals=target_state.home_goals,
            away_goals=target_state.away_goals,
            home_reds=target_state.home_reds,
            away_reds=target_state.away_reds,
            added_time=added_time,
        )
        ghost.append(
            RibbonPoint(
                minute=round(m, 2),
                label=format_minute_label(m, engine.total_minutes),
                home_win=q_post.probabilities.home_win,
                draw=q_post.probabilities.draw,
                away_win=q_post.probabilities.away_win,
                home_goals=target_state.home_goals,
                away_goals=target_state.away_goals,
                home_reds=target_state.home_reds,
                away_reds=target_state.away_reds,
                is_post_event=(idx == 0),
            )
        )

    return ghost

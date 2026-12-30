"""Player Win-Probability Added (WPA) Leaderboard with Exact Counterfactual Shot WPA."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.engine.fitted_params import default_added_time
from app.engine.momentum import event_minute_label
from app.engine.trajectory import TrajectoryEngine
from app.schemas.analytics_schema import PlayerWPAEntry, ShotEvent
from app.schemas.match_schema import EventTimelineMarker, TeamSide


def compute_shot_execution_wpa(
    engine: TrajectoryEngine,
    shot: ShotEvent,
    added_time: int,
    view: dict[str, Any] | None = None,
) -> tuple[float, float]:
    """
    Compute exact counterfactual shot WPA using `TrajectoryEngine`:

    Let q = shot.xg in (0, 1) and Delta P_goal = P_team(goal) - P_team(no goal) at shot.minute
    evaluated from the score state immediately BEFORE the shot.
      - Execution WPA if Goal:  +(1 - q) * Delta P_goal
      - Execution WPA if Miss:  -q * Delta P_goal
    Satisfies exact zero-mean martingale identity: q*(1-q)*Delta P + (1-q)*(-q*Delta P) == 0.

    `view`: the `engine.query` arguments known at the shot's minute (match length, stoppage, live statistics);
    without it, the engine's own and `added_time`.

    Returns (execution_wpa, full_goal_swing_if_scored).
    """
    kw = view if view is not None else {"added_time": added_time}
    st_pre = engine.infer_state_at_minute(shot.minute, inclusive=False)
    # Also exclude any goal at exact same timestamp belonging to this shot
    q_no_goal = engine.query(
        minute=shot.minute,
        home_goals=st_pre.home_goals,
        away_goals=st_pre.away_goals,
        home_reds=st_pre.home_reds,
        away_reds=st_pre.away_reds,
        **kw,
    )
    q_if_goal = engine.query(
        minute=shot.minute,
        home_goals=st_pre.home_goals + (1 if shot.team == "home" else 0),
        away_goals=st_pre.away_goals + (1 if shot.team == "away" else 0),
        home_reds=st_pre.home_reds,
        away_reds=st_pre.away_reds,
        **kw,
    )
    if shot.team == "home":
        delta_p_goal = max(0.0, q_if_goal.probabilities.home_win - q_no_goal.probabilities.home_win)
    else:
        delta_p_goal = max(0.0, q_if_goal.probabilities.away_win - q_no_goal.probabilities.away_win)

    q = shot.xg
    if shot.outcome == "goal":
        exec_wpa = (1.0 - q) * delta_p_goal
    else:
        exec_wpa = -q * delta_p_goal

    return round(exec_wpa, 6), round(delta_p_goal, 6)


def compute_player_wpa_leaderboard(
    markers: list[EventTimelineMarker],
    shots: list[ShotEvent],
    regular_minutes: int = 90,
    engine: TrajectoryEngine | None = None,
    added_time: int | None = None,
    view_at: Callable[[float], dict[str, Any]] | None = None,
) -> tuple[list[PlayerWPAEntry], PlayerWPAEntry | None]:
    """
    Attribute exact Win-Probability Added (WPA) to each player from Goals, Red Cards,
    and Counterfactual Shot WPA. Positive WPA benefits the player's own team. `view_at(t)`: the `engine.query`
    arguments known at minute t (see `momentum.build_ribbon_and_markers`), for each shot at its own minute.
    """
    agg: dict[tuple[str, TeamSide], dict[str, object]] = {}

    def ensure_player(name: str, team: TeamSide) -> dict[str, object]:
        clean = name.strip() or ("Home Player" if team == "home" else "Away Player")
        key = (clean, team)
        if key not in agg:
            agg[key] = {
                "player": clean,
                "team": team,
                "goals": 0,
                "red_cards": 0,
                "shots": 0,
                "xg": 0.0,
                "total_wpa": 0.0,
                "peak_abs": -1.0,
                "peak_min": None,
                "peak_vi": "",
                "peak_en": "",
            }
        return agg[key]

    # 1. Exact WPA from timeline markers (Goals & Red Cards)
    for m in markers:
        ev = m.event
        rec = ensure_player(ev.player, ev.team)
        team_swing = m.home_win_swing if ev.team == "home" else m.away_win_swing
        rec["total_wpa"] = float(rec["total_wpa"]) + team_swing
        if ev.type == "goal":
            rec["goals"] = int(rec["goals"]) + 1
        elif ev.type == "red_card":
            rec["red_cards"] = int(rec["red_cards"]) + 1

        if abs(team_swing) > float(rec["peak_abs"]):
            ev_t = ev.minute + ev.added_minute
            lbl = event_minute_label(ev.id, ev_t, regular_minutes)
            icon = "⚽" if ev.type == "goal" else "🟥"
            rec["peak_abs"] = abs(team_swing)
            rec["peak_min"] = ev_t
            rec["peak_vi"] = f"{lbl} {icon} ({team_swing * 100:+.1f}% WPA)"
            rec["peak_en"] = f"{lbl} {icon} ({team_swing * 100:+.1f}% WPA)"

    # 2. Exact Counterfactual Shot WPA (updates shot.wpa_swing in place and penalizes missed high-leverage chances)
    for sh in shots:
        rec = ensure_player(sh.player, sh.team)
        rec["shots"] = int(rec["shots"]) + 1
        rec["xg"] = float(rec["xg"]) + sh.xg

        if engine is not None:
            exec_wpa, _goal_swing = compute_shot_execution_wpa(
                engine,
                sh,
                added_time=default_added_time() if added_time is None else added_time,
                view=view_at(sh.minute) if view_at is not None else None,
            )
            sh.wpa_swing = round(exec_wpa, 5)
            if sh.outcome != "goal":
                # Goal total swing (creation + execution = delta_p_goal) is already counted via timeline marker;
                # for missed/saved/blocked shots, attribute exact counterfactual execution WPA (-q * delta_p_goal).
                rec["total_wpa"] = float(rec["total_wpa"]) + exec_wpa
                if abs(exec_wpa) > float(rec["peak_abs"]):
                    lbl = event_minute_label(sh.id, sh.minute, regular_minutes)
                    rec["peak_abs"] = abs(exec_wpa)
                    rec["peak_min"] = sh.minute
                    rec["peak_vi"] = f"{lbl} bỏ lỡ xG {sh.xg:.2f} ({exec_wpa * 100:+.1f}% WPA)"
                    rec["peak_en"] = f"{lbl} miss xG {sh.xg:.2f} ({exec_wpa * 100:+.1f}% WPA)"
        # without an engine the counterfactual swing of a missed shot cannot be computed: none is attributed

    entries = [
        PlayerWPAEntry(
            player=str(r["player"]),
            team=r["team"],  # type: ignore[arg-type]
            goals=int(r["goals"]),
            red_cards=int(r["red_cards"]),
            shots=int(r["shots"]),
            xg=round(float(r["xg"]), 2),
            total_wpa=round(float(r["total_wpa"]), 5),
            peak_moment_minute=float(r["peak_min"]) if r["peak_min"] is not None else None,
            peak_moment_vi=str(r["peak_vi"]),
            peak_moment_en=str(r["peak_en"]),
        )
        for r in agg.values()
    ]

    entries.sort(key=lambda e: (e.total_wpa, e.xg), reverse=True)
    mvp = entries[0] if entries else None
    return entries[:12], mvp

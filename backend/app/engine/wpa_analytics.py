"""Player Win-Probability Added (WPA) Leaderboard and Turning-Point Attribution."""

from __future__ import annotations

from app.engine.momentum import format_minute_label
from app.schemas.analytics_schema import PlayerWPAEntry, ShotEvent
from app.schemas.match_schema import EventTimelineMarker, TeamSide


def compute_player_wpa_leaderboard(
    markers: list[EventTimelineMarker],
    shots: list[ShotEvent],
    regular_minutes: int = 90,
) -> tuple[list[PlayerWPAEntry], PlayerWPAEntry | None]:
    """
    Attribute exact Win-Probability Added (WPA) to each player from Goals, Red Cards,
    and high-xG shot creation. Positive WPA benefits the player's own team.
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
            lbl = format_minute_label(ev_t, regular_minutes)
            icon = "⚽" if ev.type == "goal" else "🟥"
            rec["peak_abs"] = abs(team_swing)
            rec["peak_min"] = ev_t
            rec["peak_vi"] = f"{lbl} {icon} ({team_swing * 100:+.1f}% WPA)"
            rec["peak_en"] = f"{lbl} {icon} ({team_swing * 100:+.1f}% WPA)"

    # 2. Shot volume, xG, and small non-goal threat credit/miss penalty
    for sh in shots:
        rec = ensure_player(sh.player, sh.team)
        rec["shots"] = int(rec["shots"]) + 1
        rec["xg"] = float(rec["xg"]) + sh.xg
        if sh.outcome != "goal":
            # Modest xG-based threat adjustment (saved shots add small momentum, missed huge chances slightly negative)
            delta = 0.015 * sh.xg if sh.outcome == "saved" else (-0.012 * sh.xg if sh.xg > 0.3 else 0.005 * sh.xg)
            rec["total_wpa"] = float(rec["total_wpa"]) + delta
            if rec["peak_min"] is None:
                lbl = format_minute_label(sh.minute, regular_minutes)
                rec["peak_min"] = sh.minute
                rec["peak_vi"] = f"{lbl} dứt điểm (xG {sh.xg:.2f})"
                rec["peak_en"] = f"{lbl} shot (xG {sh.xg:.2f})"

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

    # Sort by highest positive impact first (keeping biggest negative impact visible too)
    entries.sort(key=lambda e: (e.total_wpa, e.xg), reverse=True)
    mvp = entries[0] if entries and entries[0].total_wpa > 0 else (entries[0] if entries else None)
    return entries[:10], mvp

"""Pluggable external live football feed adapter (API-Football + 5-League Public Scoreboard)."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from app.config import get_settings
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
)


@dataclass
class ExternalFixtureData:
    match_id: str
    league_vi: str
    league_en: str
    home_team: str
    away_team: str
    home_short: str
    away_short: str
    current_minute: float
    added_time: int
    status: MatchStatus
    state: MatchStateSnapshot
    lambda_home_pre: float = 1.50
    lambda_away_pre: float = 1.22
    events: list[MatchEvent] = field(default_factory=list)
    live_stats: LiveTacticalStats = field(default_factory=LiveTacticalStats)


def _abbr(team_name: str) -> str:
    letters = "".join(ch for ch in team_name if ch.isalpha())
    return (letters[:3] or team_name[:3] or "FC").upper()


async def fetch_external_live_fixtures() -> list[ExternalFixtureData]:
    """
    Fetch live fixtures from API-Football (when FOOTBALL_API_KEY is configured)
    or public ESPN Soccer Scoreboard across 5 top leagues (EPL, UCL, La Liga, Serie A, Bundesliga).
    """
    settings = get_settings()
    fixtures: list[ExternalFixtureData] = []

    # 1. Official API-Football v3 adapter
    if settings.football_api_key:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(
                    f"{settings.football_api_base_url}/fixtures",
                    params={"live": "all"},
                    headers={"x-apisports-key": settings.football_api_key},
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    for item in (payload.get("response") or [])[:12]:
                        fix = item.get("fixture") or {}
                        league = item.get("league") or {}
                        teams = item.get("teams") or {}
                        goals = item.get("goals") or {}
                        fid = str(fix.get("id", ""))
                        if not fid:
                            continue
                        h_name = (teams.get("home") or {}).get("name") or "Home"
                        a_name = (teams.get("away") or {}).get("name") or "Away"
                        elapsed = float((fix.get("status") or {}).get("elapsed") or 0)
                        extra = int((fix.get("status") or {}).get("extra") or 3)
                        evs: list[MatchEvent] = []
                        h_reds = 0
                        a_reds = 0
                        for idx, raw_ev in enumerate(item.get("events") or []):
                            ev_type = (raw_ev.get("type") or "").lower()
                            detail = (raw_ev.get("detail") or "").lower()
                            ev_team_name = (raw_ev.get("team") or {}).get("name") or ""
                            side = "home" if ev_team_name == h_name else "away"
                            ev_min = float((raw_ev.get("time") or {}).get("elapsed") or elapsed)
                            ev_extra = int((raw_ev.get("time") or {}).get("extra") or 0)
                            player = (raw_ev.get("player") or {}).get("name") or ""
                            if ev_type == "goal" and "missed" not in detail:
                                evs.append(
                                    MatchEvent(
                                        id=f"af-{fid}-{idx}",
                                        minute=ev_min,
                                        added_minute=ev_extra,
                                        type="goal",
                                        team=side,
                                        player=player,
                                    )
                                )
                            elif ev_type == "card" and "red" in detail:
                                if side == "home":
                                    h_reds += 1
                                else:
                                    a_reds += 1
                                evs.append(
                                    MatchEvent(
                                        id=f"af-{fid}-{idx}",
                                        minute=ev_min,
                                        added_minute=ev_extra,
                                        type="red_card",
                                        team=side,
                                        player=player,
                                    )
                                )
                        lg_name = league.get("name") or "Live Football"
                        fixtures.append(
                            ExternalFixtureData(
                                match_id=f"ext-{fid}",
                                league_vi=lg_name,
                                league_en=lg_name,
                                home_team=h_name,
                                away_team=a_name,
                                home_short=_abbr(h_name),
                                away_short=_abbr(a_name),
                                current_minute=elapsed,
                                added_time=max(2, extra),
                                status="live",
                                state=MatchStateSnapshot(
                                    home_goals=int(goals.get("home") or 0),
                                    away_goals=int(goals.get("away") or 0),
                                    home_reds=h_reds,
                                    away_reds=a_reds,
                                ),
                                events=evs,
                            )
                        )
                    if fixtures:
                        return fixtures
        except Exception:
            pass

    # 2. Best-effort public ESPN Soccer Scoreboard across 5 top leagues
    if settings.enable_public_scoreboard:
        leagues = [
            ("eng.1", "Ngoại Hạng Anh · Feed", "Premier League · Feed"),
            ("uefa.champions", "Champions League · Feed", "Champions League · Feed"),
            ("esp.1", "La Liga · Feed", "La Liga · Feed"),
            ("ita.1", "Serie A · Feed", "Serie A · Feed"),
            ("ger.1", "Bundesliga · Feed", "Bundesliga · Feed"),
        ]
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                for slug, lg_vi, lg_en in leagues:
                    try:
                        resp = await client.get(
                            f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
                        )
                        if resp.status_code != 200:
                            continue
                        data = resp.json()
                    except Exception:
                        continue

                    for event in (data.get("events") or [])[:3]:
                        comp = (event.get("competitions") or [{}])[0]
                        competitors = comp.get("competitors") or []
                        if len(competitors) < 2:
                            continue
                        home_c = next(
                            (c for c in competitors if c.get("homeAway") == "home"),
                            competitors[0],
                        )
                        away_c = next(
                            (c for c in competitors if c.get("homeAway") == "away"),
                            competitors[1],
                        )
                        status_type = ((comp.get("status") or {}).get("type") or {}).get("state", "pre")
                        disp_clock = (comp.get("status") or {}).get("displayClock") or "0'"
                        digits = "".join(ch for ch in disp_clock.split("+")[0] if ch.isdigit())
                        minute_val = float(digits) if digits else (90.0 if status_type == "post" else 0.0)
                        m_status: MatchStatus = (
                            "live" if status_type == "in" else ("ft" if status_type == "post" else "pre_match")
                        )
                        h_team = (home_c.get("team") or {}).get("shortDisplayName") or "Home"
                        a_team = (away_c.get("team") or {}).get("shortDisplayName") or "Away"
                        h_abbr = (home_c.get("team") or {}).get("abbreviation") or _abbr(h_team)
                        a_abbr = (away_c.get("team") or {}).get("abbreviation") or _abbr(a_team)

                        # Extract basic live stats if present in ESPN competitor statistics
                        def _stat(comp_obj: dict, name: str, default: float = 0.0) -> float:
                            for st in comp_obj.get("statistics") or []:
                                if st.get("name") == name:
                                    try:
                                        return float(st.get("displayValue") or default)
                                    except ValueError:
                                        return default
                            return default

                        h_poss = _stat(home_c, "possessionPct", 50.0)
                        a_poss = max(5.0, min(95.0, 100.0 - h_poss)) if h_poss else 50.0
                        h_shots = int(_stat(home_c, "totalShots", 0))
                        a_shots = int(_stat(away_c, "totalShots", 0))
                        h_sot = int(_stat(home_c, "shotsOnTarget", 0))
                        a_sot = int(_stat(away_c, "shotsOnTarget", 0))

                        fixtures.append(
                            ExternalFixtureData(
                                match_id=f"espn-{event.get('id')}",
                                league_vi=lg_vi,
                                league_en=lg_en,
                                home_team=h_team,
                                away_team=a_team,
                                home_short=h_abbr[:4].upper(),
                                away_short=a_abbr[:4].upper(),
                                current_minute=minute_val,
                                added_time=4,
                                status=m_status,
                                state=MatchStateSnapshot(
                                    home_goals=int(home_c.get("score") or 0),
                                    away_goals=int(away_c.get("score") or 0),
                                    home_reds=0,
                                    away_reds=0,
                                ),
                                live_stats=LiveTacticalStats(
                                    home_shots=h_shots,
                                    away_shots=a_shots,
                                    home_sot=h_sot,
                                    away_sot=a_sot,
                                    home_possession=max(5.0, min(95.0, h_poss)),
                                    away_possession=a_poss,
                                ),
                            )
                        )
        except Exception:
            pass

    return fixtures

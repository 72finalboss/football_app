"""Pluggable external live football feed adapter (API-Football + Public Scoreboard fallback)."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from app.config import get_settings
from app.schemas.match_schema import MatchEvent, MatchStateSnapshot, MatchStatus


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


def _abbr(team_name: str) -> str:
    letters = "".join(ch for ch in team_name if ch.isalpha())
    return (letters[:3] or team_name[:3] or "FC").upper()


async def fetch_external_live_fixtures() -> list[ExternalFixtureData]:
    """
    Fetch live matches from API-Football (when FOOTBALL_API_KEY is configured)
    or public ESPN Soccer Scoreboard endpoints (best-effort, non-blocking).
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
                    for item in (payload.get("response") or [])[:8]:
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

    # 2. Best-effort public ESPN soccer scoreboard fallback
    if settings.enable_public_scoreboard:
        leagues = [
            ("eng.1", "Ngoại Hạng Anh (Live Feed)", "Premier League (Live Feed)"),
            ("uefa.champions", "Champions League (Live Feed)", "Champions League (Live Feed)"),
        ]
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                for slug, lg_vi, lg_en in leagues:
                    resp = await client.get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard")
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    for event in (data.get("events") or [])[:4]:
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
                            )
                        )
        except Exception:
            pass

    return fixtures

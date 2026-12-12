"""Club season records (MP, GF, GA) for the custom-match presets, aggregated from OpenFootball results
(`openfootball/football.json`, public domain), cached for an hour. Nothing is shown when the source is unreachable.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.schemas.match_schema import TeamPresetEntry
from app.services.cache_service import cache_service

OPENFOOTBALL_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"

OPENFOOTBALL_LEAGUES: tuple[tuple[str, str], ...] = (
    ("en.1", "Premier League"),
    ("es.1", "La Liga"),
    ("de.1", "1. Bundesliga"),
    ("it.1", "Serie A"),
    ("fr.1", "Ligue 1"),
)

ESPN_TO_OPENFOOTBALL_LEAGUE: dict[str, str] = {
    "eng.1": "en.1",
    "esp.1": "es.1",
    "de.1": "de.1",
    "ger.1": "de.1",
    "ita.1": "it.1",
    "fra.1": "fr.1",
}

def _extract_completed_matches(
    matches: list[dict[str, Any]],
) -> list[tuple[str, str, str, int, int]]:
    rows: list[tuple[str, str, str, int, int]] = []
    for m in matches:
        sc = m.get("score")
        ft: list[Any] | None = None
        if isinstance(sc, dict):
            raw_ft = sc.get("ft")
            if isinstance(raw_ft, list) and len(raw_ft) == 2:
                ft = raw_ft
        elif isinstance(sc, list) and len(sc) == 2:
            ft = sc
        if ft is None or ft[0] is None or ft[1] is None:
            continue
        t1 = str(m.get("team1") or "").strip()
        t2 = str(m.get("team2") or "").strip()
        if not t1 or not t2:
            continue
        try:
            g1, g2 = int(ft[0]), int(ft[1])
        except (TypeError, ValueError):
            continue
        m_date = str(m.get("date") or "2026-01-01")[:10]
        rows.append((m_date, t1, t2, g1, g2))
    return rows


def _aggregate_openfootball_matches(
    matches: list[dict[str, Any]],
    league_code: str,
    league_name: str,
    season: str,
) -> list[TeamPresetEntry]:
    stats: dict[str, list[int]] = {}
    for _, t1, t2, g1, g2 in _extract_completed_matches(matches):
        s1 = stats.setdefault(t1, [0, 0, 0])
        s1[0] += 1
        s1[1] += g1
        s1[2] += g2

        s2 = stats.setdefault(t2, [0, 0, 0])
        s2[0] += 1
        s2[1] += g2
        s2[2] += g1

    entries: list[TeamPresetEntry] = []
    for tname, (mp, gf, ga) in stats.items():
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in tname).strip("-")
        entries.append(
            TeamPresetEntry(
                team_id=f"of-{season}-{league_code}-{slug}",
                team_name=tname,
                league_code=league_code,
                league_name=league_name,
                season=season,
                matches_played=mp,
                goals_for=gf,
                goals_against=ga,
            )
        )
    entries.sort(key=lambda e: (e.goals_for - e.goals_against, e.goals_for), reverse=True)
    return entries


async def list_team_presets(
    season: str = "2026-27",
    league: str | None = None,
) -> list[TeamPresetEntry]:
    """Club season records (MP, GF, GA) across the Big-5 leagues from OpenFootball results."""
    safe_season = season if season in ("2026-27", "2025-26", "2024-25") else "2026-27"
    target_leagues = (
        [(c, n) for c, n in OPENFOOTBALL_LEAGUES if c == league]
        if league
        else list(OPENFOOTBALL_LEAGUES)
    )
    if not target_leagues:
        target_leagues = list(OPENFOOTBALL_LEAGUES)

    redis_key = f"openfootball_presets_v2:{safe_season}:{league or 'all'}"
    cached = await cache_service.get(redis_key)
    if cached:
        try:
            raw_list = json.loads(cached)
            return [TeamPresetEntry(**it) for it in raw_list]
        except Exception:
            pass

    out: list[TeamPresetEntry] = []
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            for l_code, l_name in target_leagues:
                url = f"{OPENFOOTBALL_BASE}/{safe_season}/{l_code}.json"
                resp = await client.get(url)
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                out.extend(
                    _aggregate_openfootball_matches(
                        payload.get("matches") or [],
                        league_code=l_code,
                        league_name=l_name,
                        season=safe_season,
                    )
                )
    except Exception:
        pass

    # Sort globally by goal difference / league grouping so top contenders appear cleanly
    out.sort(key=lambda e: (e.league_code, -(e.goals_for - e.goals_against), e.team_name))
    if not out:
        return out  # source unreachable: no presets (never invented records), and nothing cached
    await cache_service.set(
        redis_key,
        json.dumps([e.model_dump() for e in out]),
        ttl_seconds=3600,
    )
    return out

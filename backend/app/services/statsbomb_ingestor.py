"""StatsBomb / Hudl Open Data Bundled Loader, 80-Season Catalog Browser & Live Match Stream Importer."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from app.engine.club_ratings import SeasonFallbackConfig, season_walkforward_lambdas
from app.engine.fitted_params import get_fitted_params
from app.engine.match_timeline import parse_statsbomb_events
from app.engine.player_profiles import default_profile_fields
from app.schemas.match_schema import StatsBombCatalogEntry, StatsBombSeasonEntry
from app.services.cache_service import cache_service
from app.services.club_ratings_service import get_statsbomb_club_prior
from app.services.international_ratings_service import (
    STATSBOMB_NATIONAL_TEAM_SLUGS,
    get_cached_international_priors_sync,
    get_international_ratings_index,
)

BUNDLED_DIR = Path(__file__).resolve().parents[1] / "data" / "statsbomb_bundled"
LOCAL_SB_CACHE = Path(__file__).resolve().parents[2] / ".statsbomb_cache"
SB_RAW_BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"

FLAGSHIP_BUNDLE_ORDER: tuple[str, ...] = (
    "sb-3943043",  # UEFA Euro 2024 Final: Spain vs England
    "sb-3942226",  # UEFA Euro 2024 QF: Spain vs Germany (ET + Red Card)
    "sb-3869685",  # FIFA World Cup 2022 Final: Argentina vs France (3-3 + Shootout)
    "sb-2302764",  # UEFA Champions League 2005 Final: AC Milan vs Liverpool (3-3)
    "sb-18245",    # UEFA Champions League 2018 Final: Real Madrid vs Liverpool (Bale bench impact)
)

# Prioritized featured competition-seasons (shown first ahead of the remaining ~80 open-data seasons)
FEATURED_SB_PRIORITY: dict[tuple[int, int], int] = {
    (55, 282): 1,    # UEFA Euro 2024 (51)
    (43, 106): 2,    # FIFA World Cup 2022 (64)
    (223, 282): 3,   # Copa America 2024 (32)
    (9, 281): 4,     # Bundesliga 2023/24 Leverkusen Invincibles (34)
    (1267, 107): 5,  # AFCON 2023 (52)
    (55, 43): 6,     # UEFA Euro 2020 (51)
    (43, 3): 7,      # FIFA World Cup 2018 (64)
    (2, 27): 8,      # Premier League 2015/16 (380)
    (11, 27): 9,     # La Liga 2015/16 (380)
    (12, 27): 10,    # Serie A 2015/16 (380)
    (9, 27): 11,     # 1. Bundesliga 2015/16 (306)
    (7, 27): 12,     # Ligue 1 2015/16 (377)
    (2, 44): 13,     # Premier League 2003/04 Arsenal Invincibles (38)
    (16, 4): 14,     # UCL 2018/19 Final
    (16, 1): 15,     # UCL 2017/18 Final
    (16, 37): 16,    # UCL 2004/05 Final
    (72, 107): 17,   # Women's World Cup 2023 (64)
}

SUPPORTED_SB_COMPETITIONS: dict[tuple[int, int], str] = {
    (55, 282): "UEFA Euro (2024)",
    (43, 106): "FIFA World Cup (2022)",
    (223, 282): "Copa America (2024)",
    (9, 281): "1. Bundesliga (2023/2024)",
    (1267, 107): "African Cup of Nations (2023)",
    (55, 43): "UEFA Euro (2020)",
    (43, 3): "FIFA World Cup (2018)",
    (2, 27): "Premier League (2015/2016)",
    (11, 27): "La Liga (2015/2016)",
    (12, 27): "Serie A (2015/2016)",
    (9, 27): "1. Bundesliga (2015/2016)",
    (7, 27): "Ligue 1 (2015/2016)",
    (2, 44): "Premier League (2003/2004)",
    (16, 4): "Champions League (2018/2019)",
    (16, 1): "Champions League (2017/2018)",
    (16, 37): "Champions League (2004/2005)",
    (72, 107): "Women's World Cup (2023)",
}


def _normalize_pos(sb_pos_name: str) -> str:
    p = sb_pos_name.lower()
    if "goalkeeper" in p:
        return "GK"
    if "back" in p or "defender" in p or "wing back" in p:
        return "DF"
    if "forward" in p or "striker" in p or "wing" in p:
        return "FW"
    return "MF"


def load_bundled_statsbomb_dicts() -> list[dict[str, Any]]:
    """Load the 5 full-fidelity bundled StatsBomb flagship matches in canonical order."""
    loaded: list[dict[str, Any]] = []
    seen: set[str] = set()
    for mid in FLAGSHIP_BUNDLE_ORDER:
        fp = BUNDLED_DIR / f"{mid}.json"
        if fp.exists():
            loaded.append(json.loads(fp.read_text(encoding="utf-8")))
            seen.add(mid)
    if BUNDLED_DIR.exists():
        for extra in sorted(BUNDLED_DIR.glob("sb-*.json")):
            stem = extra.stem
            if stem not in seen:
                loaded.append(json.loads(extra.read_text(encoding="utf-8")))
    return loaded


async def _fetch_sb_json_async(rel_path: str, ttl_seconds: int = 3600) -> Any:
    """Fetch JSON from local StatsBomb cache, Redis, or GitHub raw Hudl/StatsBomb Open Data."""
    local_file = LOCAL_SB_CACHE / rel_path
    if local_file.exists():
        return json.loads(local_file.read_text(encoding="utf-8"))

    redis_key = f"sb_open_v3:{rel_path}"
    cached = await cache_service.get(redis_key)
    if cached:
        return json.loads(cached)

    async with httpx.AsyncClient(timeout=14.0, follow_redirects=True) as client:
        resp = await client.get(f"{SB_RAW_BASE}/{rel_path}")
        resp.raise_for_status()
        text = resp.text
    await cache_service.set(redis_key, text, ttl_seconds=ttl_seconds)
    return json.loads(text)


async def list_statsbomb_competitions() -> list[StatsBombSeasonEntry]:
    """List all ~80 Hudl/StatsBomb Open Data competition-seasons (3,960+ real matches)."""
    try:
        raw_comps = await _fetch_sb_json_async("competitions.json", ttl_seconds=21600)
    except Exception:
        return [
            StatsBombSeasonEntry(
                competition_id=cid,
                season_id=sid,
                competition_name=lbl,
                season_name="",
                label=lbl,
                is_featured=(cid, sid) in FEATURED_SB_PRIORITY,
            )
            for (cid, sid), lbl in SUPPORTED_SB_COMPETITIONS.items()
        ]

    seen: set[tuple[int, int]] = set()
    entries: list[StatsBombSeasonEntry] = []
    for item in raw_comps:
        cid = int(item["competition_id"])
        sid = int(item["season_id"])
        if (cid, sid) in seen:
            continue
        seen.add((cid, sid))
        c_name = str(item.get("competition_name") or f"Comp {cid}")
        s_name = str(item.get("season_name") or f"{sid}")
        country = str(item.get("country_name") or "")
        gender = str(item.get("competition_gender") or "male")
        SUPPORTED_SB_COMPETITIONS[(cid, sid)] = f"{c_name} ({s_name})"
        gender_tag = " [Women]" if gender == "female" else ""
        entries.append(
            StatsBombSeasonEntry(
                competition_id=cid,
                season_id=sid,
                competition_name=c_name,
                season_name=s_name,
                country_name=country,
                competition_gender=gender,
                label=f"{c_name} · {s_name}{gender_tag}",
                is_featured=(cid, sid) in FEATURED_SB_PRIORITY,
            )
        )

    entries.sort(
        key=lambda e: (
            0 if (e.competition_id, e.season_id) in FEATURED_SB_PRIORITY else 1,
            FEATURED_SB_PRIORITY.get((e.competition_id, e.season_id), 999),
            e.competition_name,
            e.season_name,
        )
    )
    return entries


async def _resolve_sb_comp_label(competition_id: int, season_id: int) -> str:
    if (competition_id, season_id) in SUPPORTED_SB_COMPETITIONS:
        return SUPPORTED_SB_COMPETITIONS[(competition_id, season_id)]
    await list_statsbomb_competitions()
    return SUPPORTED_SB_COMPETITIONS.get(
        (competition_id, season_id),
        f"StatsBomb Comp {competition_id}/{season_id}",
    )


async def list_statsbomb_catalog(
    competition_id: int = 55,
    season_id: int = 282,
) -> list[StatsBombCatalogEntry]:
    """List real matches from any Hudl/StatsBomb Open Data competition-season."""
    comp_name = await _resolve_sb_comp_label(competition_id, season_id)
    bundled_ids = {
        int(p.stem.replace("sb-", ""))
        for p in BUNDLED_DIR.glob("sb-*.json")
        if p.stem.replace("sb-", "").isdigit()
    }
    raw_matches = await _fetch_sb_json_async(f"matches/{competition_id}/{season_id}.json")
    entries: list[StatsBombCatalogEntry] = []
    for m in raw_matches:
        mid = int(m["match_id"])
        stage = (m.get("competition_stage") or {}).get("name", "")
        entries.append(
            StatsBombCatalogEntry(
                statsbomb_match_id=mid,
                competition_id=competition_id,
                season_id=season_id,
                competition_name=comp_name,
                match_date=str(m.get("match_date") or ""),
                stage=stage,
                home_team=m["home_team"]["home_team_name"],
                away_team=m["away_team"]["away_team_name"],
                home_score=int(m.get("home_score") or 0),
                away_score=int(m.get("away_score") or 0),
                is_bundled=(mid in bundled_ids),
            )
        )
    entries.sort(key=lambda e: (e.is_bundled, e.match_date, e.statsbomb_match_id), reverse=True)
    return entries


def _sb_date(raw: Any) -> date | None:
    try:
        return date.fromisoformat(str(raw or "")[:10])
    except ValueError:
        return None


async def resolve_statsbomb_prematch_priors(
    statsbomb_match_id: int,
    competition_id: int,
    matches_list: list[dict[str, Any]],
    h_name: str,
    a_name: str,
    m_date: str,
) -> tuple[float, float]:
    """Leak-free pre-match (lambda_H^0, lambda_A^0) for a StatsBomb match — never uses the match or anything after it:
      1. men's national teams: Elo x GLM over full-international results before kickoff;
      2. men's club matches covered by football-data.co.uk: the precomputed club Elo x GLM table;
      3. otherwise the in-competition walk-forward fallback over this competition-season's EARLIER fixtures.
    """
    intl_slug = STATSBOMB_NATIONAL_TEAM_SLUGS.get(int(competition_id))
    if intl_slug and m_date:
        await get_international_ratings_index()
        intl_pair = get_cached_international_priors_sync(h_name, a_name, match_date=m_date, league_slug=intl_slug)
        if intl_pair is not None:
            return intl_pair
    club_pair = get_statsbomb_club_prior(statsbomb_match_id)
    if club_pair is not None:
        return club_pair
    cfg = SeasonFallbackConfig.from_fitted(get_fitted_params().club_prior.season_fallback)
    kickoff = _sb_date(m_date)
    if kickoff is None:
        return round(cfg.global_home_goals, 2), round(cfg.global_away_goals, 2)
    history = []
    for row in matches_list:
        d_row = _sb_date(row.get("match_date"))
        if d_row is None or row.get("home_score") is None or row.get("away_score") is None:
            continue
        history.append(
            (
                d_row,
                (row.get("home_team") or {}).get("home_team_name"),
                (row.get("away_team") or {}).get("away_team_name"),
                int(row["home_score"]),
                int(row["away_score"]),
            )
        )
    lh, la = season_walkforward_lambdas(history, h_name, a_name, kickoff, cfg)
    return round(lh, 2), round(la, 2)


async def fetch_or_build_statsbomb_bundle(
    statsbomb_match_id: int,
    competition_id: int = 55,
    season_id: int = 282,
    initial_minute: float | None = None,
) -> dict[str, Any]:
    """Load bundled StatsBomb match JSON if present, or fetch & parse live from Hudl/StatsBomb Open Data."""
    bundled_path = BUNDLED_DIR / f"sb-{statsbomb_match_id}.json"
    if bundled_path.exists():
        data = json.loads(bundled_path.read_text(encoding="utf-8"))
        if initial_minute is not None:
            data["initial_minute"] = float(initial_minute)
        return data

    matches_list = await _fetch_sb_json_async(f"matches/{competition_id}/{season_id}.json")
    meta = next((m for m in matches_list if int(m["match_id"]) == int(statsbomb_match_id)), None)
    evs = await _fetch_sb_json_async(f"events/{statsbomb_match_id}.json")
    lus = await _fetch_sb_json_async(f"lineups/{statsbomb_match_id}.json")

    if meta is not None:
        h_name = meta["home_team"]["home_team_name"]
        a_name = meta["away_team"]["away_team_name"]
        m_date = str(meta.get("match_date") or "")
        stage = (meta.get("competition_stage") or {}).get("name", "")
    else:
        teams_seen = [lu["team_name"] for lu in lus]
        h_name = teams_seen[0] if len(teams_seen) >= 1 else "Home"
        a_name = teams_seen[1] if len(teams_seen) >= 2 else "Away"
        m_date = ""
        stage = ""

    comp_label = await _resolve_sb_comp_label(competition_id, season_id)
    lam_h_pre, lam_a_pre = await resolve_statsbomb_prematch_priors(
        statsbomb_match_id, competition_id, matches_list, h_name, a_name, m_date
    )

    starters_set: dict[str, set[str]] = {h_name: set(), a_name: set()}
    for e in evs:
        if e["type"]["name"] == "Starting XI":
            for pl in e.get("tactics", {}).get("lineup", []):
                starters_set.setdefault(e["team"]["name"], set()).add(pl["player"]["name"])

    roster_list: list[dict[str, Any]] = []
    for lu_team in lus:
        tname = lu_team["team_name"]
        side = "home" if tname == h_name else "away"
        for pl in lu_team.get("lineup", []):
            pname = pl["player_name"]
            pos_list = pl.get("positions") or []
            raw_pos = pos_list[0].get("position", "") if pos_list else "MF"
            pos = _normalize_pos(raw_pos) if len(raw_pos) > 2 else (raw_pos or "MF")
            is_st = pname in starters_set.get(tname, set())

            # Calibrated position baselines and penalty / keeper rates (fitted on training matches): this match's own
            # events never inform its pre-match player profiles.
            base = default_profile_fields(pos)

            roster_list.append(
                {
                    "player_id": f"sb-p-{pl['player_id']}",
                    "name": pname,
                    "team": side,
                    "jersey": pl.get("jersey_number"),
                    "position": pos,
                    "is_starter": is_st,
                    "is_on_pitch": is_st,
                    "minutes_played": 0.0,
                    "xg_per90": base["xg_per90"],
                    "xa_per90": base["xa_per90"],
                    "penalty_conversion": base["penalty_conversion"],
                    "gk_penalty_save_pct": base["gk_penalty_save_pct"],
                    "source": "statsbomb",
                }
            )

    feed = parse_statsbomb_events(evs, h_name, a_name, f"sb-{statsbomb_match_id}")
    has_et = feed.regulation_minutes == 120
    shootout_takers = feed.shootout_takers
    is_ko = has_et or bool(shootout_takers["home"]) or ("Final" in stage or "Round" in stage or "Quarter" in stage or "Semi" in stage)
    stage_lbl = f" · {stage}" if stage else ""

    return {
        "match_id": f"sb-{statsbomb_match_id}",
        "statsbomb_match_id": int(statsbomb_match_id),
        "match_date": m_date,
        "league_vi": f"{comp_label}{stage_lbl} (StatsBomb)",
        "league_en": f"{comp_label}{stage_lbl} (StatsBomb)",
        "home_team": h_name,
        "away_team": a_name,
        "lambda_home_pre": lam_h_pre,
        "lambda_away_pre": lam_a_pre,
        "initial_minute": float(initial_minute) if initial_minute is not None else 65.0,
        "headline_vi": f"Dữ liệu sự kiện StatsBomb thực tế ({len(feed.shots)} cú sút, {len(roster_list)} cầu thủ)",
        "headline_en": f"Official StatsBomb event stream ({len(feed.shots)} real shots, {len(roster_list)} players)",
        "knockout": {"enabled": is_ko, "is_two_leg": False},
        "roster": roster_list,
        **feed.bundle_fields(),
    }

"""StatsBomb / Hudl Open Data: the bundled replays, the 80-season catalog, and the data of any other match (built for
a device to play, never added to the server's matches: `LiveMatchManager.statsbomb_seed`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx

from app.engine.match_timeline import listed_team_names, parse_statsbomb_events, use_listed_team_names
from app.engine.player_profiles import default_profile_fields
from app.schemas.match_schema import StatsBombCatalogEntry, StatsBombSeasonEntry
from app.services.cache_service import cache_service
from app.services.prematch_prior import PreMatchPrior, prematch_prior

BUNDLED_DIR = Path(__file__).resolve().parents[1] / "data" / "statsbomb_bundled"
LOCAL_SB_CACHE = Path(__file__).resolve().parents[2] / ".statsbomb_cache"
SB_RAW_BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"
# a match's event file is 2-5 MB of JSON (parsed, ~10x that in memory): a larger one is refused before it is parsed
MAX_SB_FILE_BYTES = 15 * 1024 * 1024


class StatsBombFileTooLargeError(Exception):
    """A StatsBomb open-data file over `MAX_SB_FILE_BYTES`."""

FLAGSHIP_BUNDLE_ORDER: tuple[str, ...] = (
    "sb-3943043",  # UEFA Euro 2024 Final: Spain vs England
    "sb-3942226",  # UEFA Euro 2024 QF: Spain vs Germany
    "sb-3869685",  # FIFA World Cup 2022 Final: Argentina vs France
    "sb-2302764",  # UEFA Champions League 2005 Final: AC Milan vs Liverpool
    "sb-18245",    # UEFA Champions League 2018 Final: Real Madrid vs Liverpool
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


async def _fetch_sb_bytes(rel_path: str) -> bytes:
    """A match's event or line-up file from the local StatsBomb cache or Hudl/StatsBomb Open Data, at most
    `MAX_SB_FILE_BYTES`. Never cached: only the match built from it is (`LiveMatchManager.statsbomb_seed`)."""
    local_file = LOCAL_SB_CACHE / rel_path
    if local_file.exists():
        if local_file.stat().st_size > MAX_SB_FILE_BYTES:
            raise StatsBombFileTooLargeError(rel_path)
        return await asyncio.to_thread(local_file.read_bytes)
    buf = bytearray()
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        async with client.stream("GET", f"{SB_RAW_BASE}/{rel_path}") as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes():
                buf += chunk
                if len(buf) > MAX_SB_FILE_BYTES:
                    raise StatsBombFileTooLargeError(rel_path)
    return bytes(buf)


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


async def fetch_or_build_statsbomb_bundle(
    statsbomb_match_id: int,
    competition_id: int = 55,
    season_id: int = 282,
    initial_minute: float | None = None,
    prior: PreMatchPrior | None = None,
) -> dict[str, Any]:
    """Load bundled StatsBomb match JSON if present, or fetch & parse live from Hudl/StatsBomb Open Data. The match's
    files are parsed in a worker thread, so the event loop keeps answering meanwhile (each is at most
    `MAX_SB_FILE_BYTES`)."""
    bundled_path = BUNDLED_DIR / f"sb-{statsbomb_match_id}.json"
    if bundled_path.exists():
        data: dict[str, Any] = await asyncio.to_thread(lambda: json.loads(bundled_path.read_text(encoding="utf-8")))
        if initial_minute is not None:
            data["initial_minute"] = float(initial_minute)
        return data

    matches_list = await _fetch_sb_json_async(f"matches/{competition_id}/{season_id}.json")
    meta = next((m for m in matches_list if int(m["match_id"]) == int(statsbomb_match_id)), None)
    evs_raw = await _fetch_sb_bytes(f"events/{statsbomb_match_id}.json")
    lus: list[dict[str, Any]] = await asyncio.to_thread(json.loads, await _fetch_sb_bytes(f"lineups/{statsbomb_match_id}.json"))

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
    sb_prior = await (prior or prematch_prior()).resolve_statsbomb(
        statsbomb_match_id, competition_id, matches_list, h_name, a_name, m_date
    )
    lam_h_pre, lam_a_pre = sb_prior.lambdas
    roster_list, feed_fields = await asyncio.to_thread(
        _parse_match_files, evs_raw, lus, h_name, a_name, int(statsbomb_match_id), listed_team_names(meta) if meta else {}
    )
    del evs_raw
    # a knockout tie by its stage name alone: extra time or a shoot-out having been played is the match's outcome
    is_ko = "Final" in stage or "Round" in stage or "Quarter" in stage or "Semi" in stage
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
        "prior": sb_prior.info().model_dump(mode="json"),
        "initial_minute": float(initial_minute) if initial_minute is not None else 65.0,
        "headline_vi": "Dữ liệu sự kiện StatsBomb thực tế (cú sút, đội hình & thay người)",
        "headline_en": "Official StatsBomb event stream (real shots, line-ups & substitutions)",
        "knockout": {"enabled": is_ko, "is_two_leg": False},
        "roster": roster_list,
        **feed_fields,
    }


def _parse_match_files(
    evs_raw: bytes, lus: list[dict[str, Any]], h_name: str, a_name: str, statsbomb_match_id: int, listed_names: dict[int, str]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(the roster, the bundle's event fields) from a match's raw event file and its line-ups: the CPU-heavy part of
    an import, run in a worker thread."""
    evs = json.loads(evs_raw)
    use_listed_team_names(evs, listed_names)
    starters_set: dict[str, set[str]] = {h_name: set(), a_name: set()}
    for e in evs:
        if e["type"]["name"] == "Starting XI":
            for pl in e.get("tactics", {}).get("lineup", []):
                starters_set.setdefault(e["team"]["name"], set()).add(pl["player"]["name"])

    roster_list: list[dict[str, Any]] = []
    for lu_team in lus:
        tname = listed_names.get(lu_team.get("team_id"), lu_team["team_name"])
        side = "home" if tname == h_name else "away"
        for pl in lu_team.get("lineup", []):
            pname = pl["player_name"]
            pos_list = pl.get("positions") or []
            # an unused substitute has no position in StatsBomb's line-ups
            raw_pos = pos_list[0].get("position", "") if pos_list else ""
            pos = _normalize_pos(raw_pos)
            is_st = pname in starters_set.get(tname, set())

            # Calibrated position baselines and penalty / keeper rates (fitted on training matches): this match's own
            # events never inform its pre-match player profiles.
            base = default_profile_fields(pos if raw_pos else None)

            roster_list.append(
                {
                    "player_id": f"sb-p-{pl['player_id']}",
                    "name": pname,
                    "team": side,
                    "jersey": pl.get("jersey_number"),
                    "position": pos,
                    "position_known": bool(raw_pos),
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

    return roster_list, parse_statsbomb_events(evs, h_name, a_name, f"sb-{statsbomb_match_id}").bundle_fields()

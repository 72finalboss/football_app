"""StatsBomb / Hudl Open Data Bundled Loader, 80-Season Catalog Browser & Live Match Stream Importer."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

from app.engine.calibration_loader import get_calibrated_params
from app.schemas.match_schema import StatsBombCatalogEntry, StatsBombSeasonEntry
from app.services.cache_service import cache_service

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


def _compute_season_priors_from_matches(
    matches_list: list[dict[str, Any]],
    statsbomb_match_id: int,
    h_name: str,
    a_name: str,
    is_domestic: bool,
) -> tuple[float, float]:
    """Empirical-Bayes leave-one-out season scoring priors (lambda_H^0, lambda_A^0) from matches list."""
    h_hist: list[tuple[int, int]] = []
    a_hist: list[tuple[int, int]] = []
    for row in matches_list:
        if int(row.get("match_id", 0)) == int(statsbomb_match_id):
            continue
        ht = (row.get("home_team") or {}).get("home_team_name")
        at = (row.get("away_team") or {}).get("away_team_name")
        if row.get("home_score") is None or row.get("away_score") is None:
            continue
        hs, as_ = int(row["home_score"]), int(row["away_score"])
        if ht == h_name:
            h_hist.append((hs, as_))
        elif at == h_name:
            h_hist.append((as_, hs))
        if ht == a_name:
            a_hist.append((hs, as_))
        elif at == a_name:
            a_hist.append((as_, hs))

    if len(h_hist) < 2 and len(a_hist) < 2:
        return (1.42, 1.24)
    base_lg = 1.32
    k0 = 4.0
    h_att = (sum(x[0] for x in h_hist) + k0 * base_lg) / (len(h_hist) + k0)
    h_def = (sum(x[1] for x in h_hist) + k0 * base_lg) / (len(h_hist) + k0)
    a_att = (sum(x[0] for x in a_hist) + k0 * base_lg) / (len(a_hist) + k0)
    a_def = (sum(x[1] for x in a_hist) + k0 * base_lg) / (len(a_hist) + k0)
    hfa_h = 1.08 if is_domestic else 1.03
    hfa_a = 0.93 if is_domestic else 0.97
    return (
        round(max(0.45, min(3.3, math.sqrt(h_att * a_def) * hfa_h)), 2),
        round(max(0.45, min(3.3, math.sqrt(a_att * h_def) * hfa_a)), 2),
    )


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
    lam_h_pre, lam_a_pre = _compute_season_priors_from_matches(
        matches_list=matches_list,
        statsbomb_match_id=statsbomb_match_id,
        h_name=h_name,
        a_name=a_name,
        is_domestic=(competition_id in (2, 7, 9, 11, 12, 37, 44, 49, 81, 87, 131, 135, 182)),
    )
    pen_conv = float(get_calibrated_params().get("shot_xg_logistic", {}).get("penalty_conversion_rate", 0.76))

    starters_set: dict[str, set[str]] = {h_name: set(), a_name: set()}
    pass_by_id: dict[str, str] = {}
    in_match_xg: dict[str, float] = defaultdict(float)
    in_match_xa: dict[str, float] = defaultdict(float)
    in_match_def: dict[str, int] = defaultdict(int)

    for e in evs:
        et = e["type"]["name"]
        if et == "Starting XI":
            tn = e["team"]["name"]
            for pl in e.get("tactics", {}).get("lineup", []):
                starters_set.setdefault(tn, set()).add(pl["player"]["name"])
        elif et == "Pass" and "player" in e:
            pass_by_id[e["id"]] = e["player"]["name"]

    for e in evs:
        if int(e.get("period", 1)) == 5:
            continue
        et = e["type"]["name"]
        pn = e.get("player", {}).get("name", "")
        if et == "Shot" and pn:
            sxg = float(e["shot"].get("statsbomb_xg", 0.08))
            in_match_xg[pn] += sxg
            kp = e["shot"].get("key_pass_id")
            if kp and kp in pass_by_id:
                in_match_xa[pass_by_id[kp]] += sxg
        elif et in ("Interception", "Block", "Clearance", "Ball Recovery") and pn:
            in_match_def[pn] += 1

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

            pos_base_xg = {"FW": 0.34, "MF": 0.13, "DF": 0.04, "GK": 0.0}.get(pos, 0.12)
            pos_base_xa = {"FW": 0.18, "MF": 0.16, "DF": 0.06, "GK": 0.01}.get(pos, 0.10)
            pos_base_def = {"GK": 0.08, "DF": 0.16, "MF": 0.09, "FW": -0.04}.get(pos, 0.05)

            xg90 = round(0.65 * pos_base_xg + 0.35 * in_match_xg[pname], 3)
            xa90 = round(0.65 * pos_base_xa + 0.35 * in_match_xa[pname], 3)
            def90 = round(max(-0.18, min(0.28, pos_base_def + (in_match_def[pname] - 4) * 0.01)), 3)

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
                    "xg_per90": xg90,
                    "xa_per90": xa90,
                    "defensive_impact_per90": def90,
                    "penalty_conversion": 0.83 if pos == "FW" else round(pen_conv, 3),
                    "gk_penalty_save_pct": 0.21 if pos == "GK" else 0.05,
                    "source": "statsbomb",
                }
            )

    has_et = any(int(ev.get("period", 1)) in (3, 4) for ev in evs)
    max_match_min = 120 if has_et else 90
    bundle_events: list[dict[str, Any]] = []
    bundle_shots: list[dict[str, Any]] = []
    bundle_subs: list[dict[str, Any]] = []
    shootout_takers: dict[str, list[str]] = {"home": [], "away": []}
    minute_telemetry: dict[int, dict[str, int]] = defaultdict(
        lambda: {"h_passes": 0, "a_passes": 0, "h_f3": 0, "a_f3": 0, "h_cor": 0, "a_cor": 0}
    )

    for idx_e, e in enumerate(evs):
        period = int(e.get("period", 1))
        tname = e.get("team", {}).get("name", "")
        side = "home" if tname == h_name else "away"
        etype = e["type"]["name"]

        if period == 5:
            if etype == "Shot" and "player" in e:
                shootout_takers[side].append(e["player"]["name"])
            continue

        raw_unclamped = float(e.get("minute", 0)) + float(e.get("second", 0)) / 60.0
        added_m = 0
        if period == 1 and raw_unclamped > 45.0:
            added_m = max(1, int(math.ceil(raw_unclamped - 45.0)))
            raw_min = 45.0
        elif period == 2 and has_et and raw_unclamped > 90.0:
            added_m = max(1, int(math.ceil(raw_unclamped - 90.0)))
            raw_min = 90.0
        elif period == 2 and not has_et and raw_unclamped > 90.0:
            added_m = max(1, int(math.ceil(raw_unclamped - 90.0)))
            raw_min = raw_unclamped
        elif period == 3 and raw_unclamped > 105.0:
            added_m = max(1, int(math.ceil(raw_unclamped - 105.0)))
            raw_min = 105.0
        elif period == 4 and raw_unclamped > 120.0:
            added_m = max(1, int(math.ceil(raw_unclamped - 120.0)))
            raw_min = raw_unclamped
        else:
            raw_min = raw_unclamped

        m_int = max(1, int(math.ceil(raw_min)))
        max_match_min = max(max_match_min, min(128, int(math.ceil(raw_min))))

        if etype == "Pass":
            minute_telemetry[m_int]["h_passes" if side == "home" else "a_passes"] += 1
            loc = e.get("location")
            end_loc = e.get("pass", {}).get("end_location")
            if loc and end_loc and loc[0] < 80.0 and end_loc[0] >= 80.0:
                minute_telemetry[m_int]["h_f3" if side == "home" else "a_f3"] += 1
            if e.get("pass", {}).get("type", {}).get("name") == "Corner":
                minute_telemetry[m_int]["h_cor" if side == "home" else "a_cor"] += 1
        elif etype == "Carry":
            loc = e.get("location")
            end_loc = e.get("carry", {}).get("end_location")
            if loc and end_loc and loc[0] < 80.0 and end_loc[0] >= 80.0:
                minute_telemetry[m_int]["h_f3" if side == "home" else "a_f3"] += 1
        elif etype == "Substitution" and "player" in e:
            bundle_subs.append(
                {
                    "minute": round(raw_min, 1),
                    "team": side,
                    "player_out": e["player"]["name"],
                    "player_in": e.get("substitution", {}).get("replacement", {}).get("name", ""),
                }
            )
        elif etype == "Own Goal Against":
            score_side = "away" if side == "home" else "home"
            p_og = e.get("player", {}).get("name", "Own Goal")
            bundle_events.append(
                {
                    "id": f"sb-{statsbomb_match_id}-og-{idx_e}",
                    "minute": round(raw_min, 1),
                    "added_minute": added_m,
                    "type": "goal",
                    "team": score_side,
                    "player": f"{p_og} (OG)",
                    "detail_vi": "Phản lưới nhà",
                    "detail_en": "Own Goal",
                }
            )
        elif etype in ("Foul Committed", "Bad Behaviour"):
            card = (
                e.get("foul_committed", {}).get("card") or e.get("bad_behaviour", {}).get("card") or {}
            ).get("name", "")
            if "Red" in card or "Second Yellow" in card:
                bundle_events.append(
                    {
                        "id": f"sb-{statsbomb_match_id}-rc-{idx_e}",
                        "minute": round(raw_min, 1),
                        "added_minute": added_m,
                        "type": "red_card",
                        "team": side,
                        "player": e.get("player", {}).get("name", ""),
                        "detail_vi": card,
                        "detail_en": card,
                    }
                )
        elif etype == "Shot":
            sh = e["shot"]
            loc = e.get("location", [108.0, 40.0])
            norm_x = round((float(loc[0]) / 120.0) * 100.0, 2)
            norm_y = round((float(loc[1]) / 80.0) * 100.0, 2)
            if side == "away":
                norm_x = round(100.0 - norm_x, 2)
                norm_y = round(100.0 - norm_y, 2)
            out_raw = sh["outcome"]["name"]
            outcome = (
                "goal"
                if out_raw == "Goal"
                else ("saved" if out_raw in ("Saved", "Saved to Post") else ("blocked" if out_raw == "Blocked" else "off_target"))
            )
            bpart = sh.get("body_part", {}).get("name", "Right Foot")
            stype = sh.get("type", {}).get("name", "Open Play")
            xg_val = round(max(0.01, min(0.99, float(sh.get("statsbomb_xg", 0.08)))), 4)
            pname = e.get("player", {}).get("name", "")
            bundle_shots.append(
                {
                    "id": f"sb-{statsbomb_match_id}-sh-{idx_e}",
                    "minute": round(raw_min, 2),
                    "team": side,
                    "player": pname,
                    "x": max(0.5, min(99.5, norm_x)),
                    "y": max(0.5, min(99.5, norm_y)),
                    "xg": xg_val,
                    "outcome": outcome,
                    "body_part": bpart.lower().replace(" ", "_"),
                    "is_header": "Head" in bpart,
                    "is_set_piece": stype != "Open Play",
                    "under_pressure": bool(e.get("under_pressure", False)),
                    "xg_source": "statsbomb",
                }
            )
            if outcome == "goal":
                bundle_events.append(
                    {
                        "id": f"sb-{statsbomb_match_id}-g-{idx_e}",
                        "minute": round(raw_min, 1),
                        "added_minute": added_m,
                        "type": "goal",
                        "team": side,
                        "player": pname,
                        "detail_vi": f"xG {xg_val:.2f} ({bpart})",
                        "detail_en": f"xG {xg_val:.2f} ({bpart})",
                    }
                )

    total_reg = 120 if has_et else 90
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
        "total_minutes": total_reg,
        "added_time": max(2, max_match_min - total_reg),
        "headline_vi": f"Dữ liệu sự kiện StatsBomb thực tế ({len(bundle_shots)} cú sút, {len(roster_list)} cầu thủ)",
        "headline_en": f"Official StatsBomb event stream ({len(bundle_shots)} real shots, {len(roster_list)} players)",
        "knockout": {"enabled": is_ko, "is_two_leg": False},
        "events": bundle_events,
        "shots": bundle_shots,
        "substitutions": bundle_subs,
        "roster": roster_list,
        "shootout_takers": shootout_takers,
        "minute_telemetry": {str(k): v for k, v in sorted(minute_telemetry.items())},
    }

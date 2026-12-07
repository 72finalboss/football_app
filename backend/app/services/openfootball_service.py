"""OpenFootball Public-Domain Season Aggregator & Time-Decayed Poisson GLM Priors (`openfootball/football.json`).

Provides:
  1. Real Big-5 European club season records (MP, GF, GA) for `2026-27` (active) and `2025-26` (full)
     with 1h Redis caching and zero rate-limit / API-key friction.
  2. Strength-of-Schedule aware Time-Decayed L2 Poisson GLM team strength models (`fit_poisson_glm_league_model`)
     fitted over `2025-26` + `2026-27` OpenFootball results (`half_life_days=365`, `alpha=0.03`) to power
     both domestic Big-5 and cross-league European (e.g. UCL) pre-match priors `(lambda_H^0, lambda_A^0)`.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.engine.poisson_glm_priors import (
    PoissonGLMLeagueModel,
    canonicalize_team_name,
    fit_poisson_glm_league_model,
    predict_cross_league_glm_lambdas,
    predict_poisson_glm_lambdas,
)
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

# In-process cache populated by get_openfootball_glm_models() so sync ESPN parsers can query instantly
_GLM_MODELS_MEM: dict[str, PoissonGLMLeagueModel] = {}

# Embedded deterministic fallback presets if outbound GitHub Raw is unreachable in sandbox/offline mode
_OFFLINE_FALLBACK_CLUBS: list[tuple[str, str, str, int, int, int]] = [
    ("Arsenal FC", "en.1", "Premier League", 38, 84, 31),
    ("Liverpool FC", "en.1", "Premier League", 38, 86, 36),
    ("Manchester City FC", "en.1", "Premier League", 38, 82, 34),
    ("Chelsea FC", "en.1", "Premier League", 38, 69, 41),
    ("Newcastle United FC", "en.1", "Premier League", 38, 68, 44),
    ("Real Madrid CF", "es.1", "La Liga", 38, 83, 33),
    ("FC Barcelona", "es.1", "La Liga", 38, 92, 37),
    ("Club Atlético de Madrid", "es.1", "La Liga", 38, 68, 30),
    ("FC Bayern München", "de.1", "1. Bundesliga", 34, 88, 32),
    ("Bayer 04 Leverkusen", "de.1", "1. Bundesliga", 34, 76, 30),
    ("Borussia Dortmund", "de.1", "1. Bundesliga", 34, 67, 40),
    ("FC Internazionale Milano", "it.1", "Serie A", 38, 80, 32),
    ("SSC Napoli", "it.1", "Serie A", 38, 66, 29),
    ("AC Milan", "it.1", "Serie A", 38, 64, 39),
    ("Paris Saint-Germain FC", "fr.1", "Ligue 1", 34, 82, 29),
    ("Olympique de Marseille", "fr.1", "Ligue 1", 34, 67, 42),
]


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
    glm_model: PoissonGLMLeagueModel | None = None,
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
        att_val: float | None = None
        def_val: float | None = None
        if glm_model is not None:
            canon = canonicalize_team_name(tname, known_teams=glm_model.attack.keys())
            if canon in glm_model.attack:
                att_val = round(glm_model.attack[canon], 4)
                def_val = round(glm_model.defense[canon], 4)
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
                glm_attack=att_val,
                glm_defense=def_val,
            )
        )
    entries.sort(key=lambda e: (e.goals_for - e.goals_against, e.goals_for), reverse=True)
    return entries


async def get_openfootball_glm_models(
    half_life_days: float = 365.0,
    alpha: float = 0.03,
) -> dict[str, PoissonGLMLeagueModel]:
    """
    Fit & cache (1h Redis + in-memory) Time-Decayed L2 Poisson GLM strength models
    across all Big-5 European leagues using `2025-26` + `2026-27` OpenFootball results.
    """
    if _GLM_MODELS_MEM:
        return dict(_GLM_MODELS_MEM)

    redis_key = f"openfootball_glm_v1:{int(half_life_days)}:{alpha}"
    cached = await cache_service.get(redis_key)
    if cached:
        try:
            raw_map = json.loads(cached)
            loaded = {k: PoissonGLMLeagueModel.from_dict(v) for k, v in raw_map.items()}
            if loaded:
                _GLM_MODELS_MEM.update(loaded)
                return loaded
        except Exception:
            pass

    fitted: dict[str, PoissonGLMLeagueModel] = {}
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            for l_code, _ in OPENFOOTBALL_LEAGUES:
                combined_rows: list[tuple[str, str, str, int, int]] = []
                for season_tag in ("2025-26", "2026-27"):
                    resp = await client.get(f"{OPENFOOTBALL_BASE}/{season_tag}/{l_code}.json")
                    if resp.status_code == 200:
                        payload = resp.json()
                        combined_rows.extend(_extract_completed_matches(payload.get("matches") or []))
                model = fit_poisson_glm_league_model(
                    combined_rows,
                    league_code=l_code,
                    half_life_days=half_life_days,
                    alpha=alpha,
                )
                if model is not None:
                    fitted[l_code] = model
    except Exception:
        pass

    if fitted:
        _GLM_MODELS_MEM.update(fitted)
        await cache_service.set(
            redis_key,
            json.dumps({k: v.to_dict() for k, v in fitted.items()}),
            ttl_seconds=3600,
        )
    return fitted


def get_cached_glm_priors_sync(
    home_team: str,
    away_team: str,
    league_slug: str | None = None,
) -> tuple[float, float] | None:
    """
    Synchronously resolve Strength-of-Schedule Time-Decayed Poisson GLM priors `(lambda_H^0, lambda_A^0)`
    from the in-memory Big-5 GLM cache (supporting both domestic and cross-league European fixtures).
    """
    if not _GLM_MODELS_MEM:
        return None

    # 1. Preferred direct league lookup if domestic Big-5 slug provided
    mapped_code = ESPN_TO_OPENFOOTBALL_LEAGUE.get((league_slug or "").lower())
    if mapped_code and mapped_code in _GLM_MODELS_MEM:
        direct = predict_poisson_glm_lambdas(_GLM_MODELS_MEM[mapped_code], home_team, away_team)
        if direct is not None:
            return direct

    # 2. Search across all 5 Big-5 GLM models (handles UCL/UEL cross-league ties cleanly!)
    home_mod: PoissonGLMLeagueModel | None = None
    away_mod: PoissonGLMLeagueModel | None = None
    for mod in _GLM_MODELS_MEM.values():
        if home_mod is None:
            hk = canonicalize_team_name(home_team, known_teams=mod.attack.keys())
            if hk in mod.attack:
                home_mod = mod
        if away_mod is None:
            ak = canonicalize_team_name(away_team, known_teams=mod.attack.keys())
            if ak in mod.attack:
                away_mod = mod
        if home_mod is not None and away_mod is not None:
            break

    if home_mod is not None and away_mod is not None:
        return predict_cross_league_glm_lambdas(home_mod, away_mod, home_team, away_team)
    return None


async def resolve_openfootball_glm_priors(
    home_team: str,
    away_team: str,
    league_slug: str | None = None,
) -> tuple[float, float] | None:
    """Ensure Big-5 Time-Decayed Poisson GLM models are warm and predict `(lambda_H^0, lambda_A^0)`."""
    await get_openfootball_glm_models()
    return get_cached_glm_priors_sync(home_team, away_team, league_slug=league_slug)


async def list_team_presets(
    season: str = "2026-27",
    league: str | None = None,
) -> list[TeamPresetEntry]:
    """Fetch empirical club season stats (MP, GF, GA) + Poisson GLM ratings across Big-5 leagues."""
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

    glm_models = await get_openfootball_glm_models()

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
                        glm_model=glm_models.get(l_code),
                    )
                )
    except Exception:
        pass

    if not out:
        out = [
            TeamPresetEntry(
                team_id=f"of-fb-{lc}-{i}",
                team_name=nm,
                league_code=lc,
                league_name=ln,
                season=safe_season,
                matches_played=mp,
                goals_for=gf,
                goals_against=ga,
            )
            for i, (nm, lc, ln, mp, gf, ga) in enumerate(_OFFLINE_FALLBACK_CLUBS)
            if (league is None or lc == league)
        ]

    # Sort globally by goal difference / league grouping so top contenders appear cleanly
    out.sort(key=lambda e: (e.league_code, -(e.goals_for - e.goals_against), e.team_name))
    await cache_service.set(
        redis_key,
        json.dumps([e.model_dump() for e in out]),
        ttl_seconds=3600,
    )
    return out

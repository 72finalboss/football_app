"""Universal External Football Feed Adapter: Multi-Competition Sync, Direct ESPN Event/URL Import & Live Polling."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.config import get_settings
from app.engine.calibration_loader import _FALLBACK_PARAMS, get_calibrated_params
from app.engine.poisson_glm_priors import canonicalize_team_name
from app.engine.strength_model import compute_lambdas_from_season_stats
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
    PlayerProfile,
    TeamSeasonStatsInput,
    TeamSide,
)
from app.services.cache_service import cache_service
from app.services.club_ratings_service import (
    get_cached_club_priors_sync,
    get_club_ratings_index,
    is_club_rating_competition,
)
from app.services.international_ratings_service import (
    get_cached_international_priors_sync,
    get_international_ratings_index,
    is_national_team_competition,
)

ESPN_SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
ESPN_STANDINGS_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"

# Expanded 32-competition global catalog (Big-5 + European Domestic + Continental Cups + Americas/Asia + Internationals)
SUPPORTED_ESPN_COMPETITIONS: list[tuple[str, str, str]] = [
    ("eng.1", "Ngoại Hạng Anh · ESPN", "Premier League · ESPN"),
    ("esp.1", "La Liga · ESPN", "La Liga · ESPN"),
    ("ita.1", "Serie A · ESPN", "Serie A · ESPN"),
    ("ger.1", "Bundesliga · ESPN", "Bundesliga · ESPN"),
    ("fra.1", "Ligue 1 · ESPN", "Ligue 1 · ESPN"),
    ("ned.1", "Eredivisie · ESPN", "Eredivisie · ESPN"),
    ("por.1", "Primeira Liga · ESPN", "Primeira Liga · ESPN"),
    ("eng.2", "EFL Championship · ESPN", "EFL Championship · ESPN"),
    ("sco.1", "VĐQG Scotland · ESPN", "Scottish Premiership · ESPN"),
    ("bel.1", "VĐQG Bỉ · ESPN", "Belgian Pro League · ESPN"),
    ("tur.1", "Süper Lig · ESPN", "Turkish Süper Lig · ESPN"),
    ("uefa.champions", "UEFA Champions League · ESPN", "UEFA Champions League · ESPN"),
    ("uefa.europa", "UEFA Europa League · ESPN", "UEFA Europa League · ESPN"),
    ("uefa.europa.conf", "UEFA Conference League · ESPN", "UEFA Conference League · ESPN"),
    ("conmebol.libertadores", "Copa Libertadores · ESPN", "Copa Libertadores · ESPN"),
    ("conmebol.sudamericana", "Copa Sudamericana · ESPN", "Copa Sudamericana · ESPN"),
    ("afc.champions", "AFC Champions League · ESPN", "AFC Champions League · ESPN"),
    ("concacaf.champions", "Concacaf Champions · ESPN", "Concacaf Champions Cup · ESPN"),
    ("fifa.cwc", "FIFA Club World Cup · ESPN", "FIFA Club World Cup · ESPN"),
    ("usa.1", "MLS · ESPN", "MLS · ESPN"),
    ("mex.1", "Liga MX · ESPN", "Liga MX · ESPN"),
    ("bra.1", "Brasileirão Série A · ESPN", "Brasileirão Série A · ESPN"),
    ("arg.1", "VĐQG Argentina · ESPN", "Argentine Liga Profesional · ESPN"),
    ("jpn.1", "J.League · ESPN", "J1 League · ESPN"),
    ("ksa.1", "Saudi Pro League · ESPN", "Saudi Pro League · ESPN"),
    ("aus.1", "A-League · ESPN", "A-League Men · ESPN"),
    ("uefa.euro", "UEFA Euro · ESPN", "UEFA Euro · ESPN"),
    ("conmebol.america", "Copa América · ESPN", "Copa América · ESPN"),
    ("uefa.nations", "UEFA Nations League · ESPN", "UEFA Nations League · ESPN"),
    ("fifa.worldq.uefa", "Vòng Loại World Cup (UEFA)", "World Cup Qualifiers (UEFA)"),
    ("fifa.worldq.conmebol", "Vòng Loại World Cup (Nam Mỹ)", "World Cup Qualifiers (CONMEBOL)"),
    ("fifa.friendly", "Giao Hữu Quốc Tế · ESPN", "International Friendlies · ESPN"),
]

DEFAULT_SYNC_SLUGS: tuple[str, ...] = (
    "eng.1",
    "uefa.champions",
    "uefa.europa",
    "esp.1",
    "ita.1",
    "ger.1",
    "fra.1",
    "uefa.nations",
    "fifa.worldq.uefa",
    "fifa.friendly",
)

_COMP_LABELS_BY_SLUG = {slug: (vi, en) for slug, vi, en in SUPPORTED_ESPN_COMPETITIONS}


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
    espn_event_id: str | None = None
    league_slug: str = ""
    total_minutes: int = 90
    lambda_home_pre: float = field(default_factory=lambda: fallback_prior_lambdas()[0])
    lambda_away_pre: float = field(default_factory=lambda: fallback_prior_lambdas()[1])
    events: list[MatchEvent] = field(default_factory=list)
    live_stats: LiveTacticalStats = field(default_factory=LiveTacticalStats)
    roster: list[PlayerProfile] = field(default_factory=list)
    substitutions: list[dict[str, Any]] = field(default_factory=list)
    knockout_enabled: bool = False


def _abbr(team_name: str) -> str:
    letters = "".join(ch for ch in team_name if ch.isalpha())
    return (letters[:3] or team_name[:3] or "FC").upper()


def _espn_date(raw: Any) -> str | None:
    """ESPN ISO kick-off timestamp (e.g. '2024-06-14T19:00Z') -> 'YYYY-MM-DD', or None."""
    txt = str(raw or "").strip()
    return txt[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", txt) else None


def extract_espn_event_id(event_id_or_url: str) -> str | None:
    """Extract numeric ESPN soccer eventId from raw ID or any ESPN match/gamecast/commentary URL."""
    raw = (event_id_or_url or "").strip()
    if not raw:
        return None
    if raw.isdigit() and 4 <= len(raw) <= 12:
        return raw
    for pat in (
        r"(?:gameId|match/_/id|commentary/_/gameId|lineups/_/gameId)/(\d{5,12})",
        r"[?&]event=(\d{5,12})",
        r"\b(\d{6,10})\b",
    ):
        m = re.search(pat, raw)
        if m:
            return m.group(1)
    return None


def _parse_clock_minute(display_clock: str, status_state: str) -> tuple[float, int]:
    """Parse ESPN displayClock (e.g. \"67'\", \"45'+3'\", \"90'+5'\") into (minute, added_time)."""
    clk = (display_clock or "").replace("'", "").strip()
    if "+" in clk:
        parts = clk.split("+", 1)
        base_d = "".join(c for c in parts[0] if c.isdigit())
        add_d = "".join(c for c in parts[1] if c.isdigit())
        base_m = float(base_d) if base_d else 45.0
        extra_m = int(add_d) if add_d else 2
        if base_m >= 90.0:
            return base_m + extra_m, max(4, extra_m)
        return base_m, 4
    digits = "".join(c for c in clk if c.isdigit())
    if digits:
        return float(digits), 4
    if status_state == "post":
        return 90.0, 4
    return 0.0, 4


def _normalize_espn_pos(pos_abbr: str) -> str:
    p = (pos_abbr or "").upper()
    if p in ("G", "GK"):
        return "GK"
    if p in ("D", "DF", "CB", "LB", "RB", "CD", "LWB", "RWB"):
        return "DF"
    if p in ("F", "FW", "ST", "CF", "LW", "RW"):
        return "FW"
    return "MF"


async def fetch_league_standings_priors(
    client: httpx.AsyncClient,
    league_slug: str,
) -> dict[str, TeamSeasonStatsInput]:
    """
    Fetch and cache (1h TTL) league standings (MP, GF, GA) for Empirical-Bayes pre-match priors.
    """
    if not league_slug:
        return {}
    cache_key = f"espn_standings_v3:{league_slug}"
    cached = await cache_service.get(cache_key)
    if cached:
        try:
            raw_map = json.loads(cached)
            return {k: TeamSeasonStatsInput(**v) for k, v in raw_map.items()}
        except Exception:
            pass

    out: dict[str, TeamSeasonStatsInput] = {}
    try:
        resp = await client.get(f"{ESPN_STANDINGS_BASE}/{league_slug}/standings")
        if resp.status_code == 200:
            payload = resp.json()
            children = payload.get("children") or [payload]
            for grp in children:
                entries = (grp.get("standings") or {}).get("entries") or []
                for ent in entries:
                    tm = ent.get("team") or {}
                    stats_map: dict[str, float] = {}
                    for st in ent.get("stats") or []:
                        nm = st.get("name")
                        val = st.get("value")
                        if nm and isinstance(val, int | float):
                            stats_map[nm] = float(val)
                    gp = int(max(1.0, stats_map.get("gamesPlayed", 0.0)))
                    if "gamesPlayed" not in stats_map:
                        continue
                    gf = stats_map.get("pointsFor", 1.35 * gp)
                    ga = stats_map.get("pointsAgainst", 1.35 * gp)
                    inp = TeamSeasonStatsInput(
                        matches_played=gp,
                        goals_for=gf,
                        goals_against=ga,
                    )
                    for key_cand in (
                        str(tm.get("id") or ""),
                        (tm.get("displayName") or "").lower(),
                        (tm.get("shortDisplayName") or "").lower(),
                    ):
                        if key_cand:
                            out[key_cand] = inp
            if out:
                await cache_service.set(
                    cache_key,
                    json.dumps({k: v.model_dump() for k, v in out.items()}),
                    ttl_seconds=3600,
                )
    except Exception:
        pass
    return out


async def _warm_prior_indexes(slugs: list[str]) -> None:
    """Load the national-team / club ratings indexes needed by these competitions (cached for 12 h)."""
    if any(is_national_team_competition(s) for s in slugs):
        await get_international_ratings_index()
    if any(is_club_rating_competition(s) for s in slugs):
        await get_club_ratings_index()


PriorSource = Literal["intl_elo_glm", "club_elo_glm", "standings", "fallback"]


def _resolve_team_lambdas(
    standings: dict[str, TeamSeasonStatsInput],
    home_id: str,
    home_name: str,
    away_id: str,
    away_name: str,
    league_slug: str | None = None,
    match_date: str | None = None,
    neutral_site: bool | None = None,
    home_alt_name: str | None = None,
    away_alt_name: str | None = None,
    completed: bool = False,
) -> tuple[float, float]:
    """Pre-match `(lambda_H^0, lambda_A^0)`; see `resolve_team_lambdas_with_source`."""
    lam_h, lam_a, _ = resolve_team_lambdas_with_source(
        standings, home_id, home_name, away_id, away_name, league_slug=league_slug, match_date=match_date,
        neutral_site=neutral_site, home_alt_name=home_alt_name, away_alt_name=away_alt_name, completed=completed,
    )
    return lam_h, lam_a


def resolve_team_lambdas_with_source(
    standings: dict[str, TeamSeasonStatsInput],
    home_id: str,
    home_name: str,
    away_id: str,
    away_name: str,
    league_slug: str | None = None,
    match_date: str | None = None,
    neutral_site: bool | None = None,
    home_alt_name: str | None = None,
    away_alt_name: str | None = None,
    completed: bool = False,
) -> tuple[float, float, PriorSource]:
    """
    Resolve pre-match `(lambda_H^0, lambda_A^0, source)`; every source only sees results from before kickoff:
      1. National-team fixtures: Elo x time-decayed Poisson GLM over full-international results.
      2. Club fixtures in a covered league / European cup: Elo x division-aware Poisson GLM over football-data.co.uk
         league results (see `scripts/fit_and_backtest.py` for the walk-forward validation of both).
      3. Fixtures not yet finished in other competitions: current league standings (`MP, GF, GA`), which cannot
         contain this match yet. A FINISHED match never uses standings: they already include its own result.
      4. Otherwise the calibrated average home / away goals.
    """
    name_pairs = ((home_name, away_name), (home_alt_name or home_name, away_alt_name or away_name))
    if completed and not match_date:
        # without a kick-off date the rating services would rate as of TODAY, i.e. after this finished match
        fb_h, fb_a = fallback_prior_lambdas(league_slug)
        return fb_h, fb_a, "fallback"
    if is_national_team_competition(league_slug):
        for h_nm, a_nm in name_pairs:
            intl_pair = get_cached_international_priors_sync(
                h_nm, a_nm, match_date=match_date, neutral_site=neutral_site, league_slug=league_slug
            )
            if intl_pair is not None:
                return intl_pair[0], intl_pair[1], "intl_elo_glm"
    elif is_club_rating_competition(league_slug):
        for h_nm, a_nm in name_pairs:
            club_pair = get_cached_club_priors_sync(
                h_nm, a_nm, match_date=match_date, league_slug=league_slug, neutral_site=neutral_site
            )
            if club_pair is not None:
                return club_pair[0], club_pair[1], "club_elo_glm"

    if not completed:
        h_canon = canonicalize_team_name(home_name).lower()
        a_canon = canonicalize_team_name(away_name).lower()
        h_st = standings.get(home_id) or standings.get(home_name.lower()) or standings.get(h_canon)
        a_st = standings.get(away_id) or standings.get(away_name.lower()) or standings.get(a_canon)
        if h_st and a_st:
            res = compute_lambdas_from_season_stats(h_st, a_st)
            return res.lambda_home_pre, res.lambda_away_pre, "standings"
    fb_h, fb_a = fallback_prior_lambdas(league_slug)
    return fb_h, fb_a, "fallback"


def fallback_prior_lambdas(league_slug: str | None = None) -> tuple[float, float]:
    """Calibrated average (home, away) goals when no team-specific leak-free prior is available."""
    cal = get_calibrated_params()
    block = "international_prior" if is_national_team_competition(league_slug) else "club_prior"
    fb = (cal.get(block) or {}).get("fallback_lambdas") or (cal.get("club_prior") or {}).get("fallback_lambdas")
    if not fb:
        fb = _FALLBACK_PARAMS[block]["fallback_lambdas"]
    return round(float(fb[0]), 2), round(float(fb[1]), 2)


def parse_espn_summary_payload(
    event_id: str,
    summary: dict[str, Any],
    standings: dict[str, TeamSeasonStatsInput] | None = None,
) -> ExternalFixtureData | None:
    """
    Parse ESPN universal `soccer/all/summary?event={id}` payload into pure football telemetry.
    Strictly ignores non-tactical feed keys so only on-pitch coaching & broadcast data is ingested.
    """
    header = summary.get("header") or {}
    comps = header.get("competitions") or []
    if not comps:
        return None
    comp = comps[0]
    competitors = comp.get("competitors") or []
    if len(competitors) < 2:
        return None

    home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    h_tm = home_c.get("team") or {}
    a_tm = away_c.get("team") or {}
    h_id = str(h_tm.get("id") or home_c.get("id") or "")
    a_id = str(a_tm.get("id") or away_c.get("id") or "")
    h_name = h_tm.get("displayName") or h_tm.get("name") or "Home"
    a_name = a_tm.get("displayName") or a_tm.get("name") or "Away"
    h_short = (h_tm.get("abbreviation") or _abbr(h_name))[:4].upper()
    a_short = (a_tm.get("abbreviation") or _abbr(a_name))[:4].upper()

    league_info = header.get("league") or {}
    slug = str(league_info.get("slug") or "")
    raw_lg_name = league_info.get("name") or "Live Football"
    lg_vi, lg_en = _COMP_LABELS_BY_SLUG.get(slug, (f"{raw_lg_name} · ESPN", f"{raw_lg_name} · ESPN"))

    status_obj = comp.get("status") or {}
    status_state = ((status_obj.get("type") or {}).get("state") or "pre").lower()
    disp_clock = str(status_obj.get("displayClock") or "")
    cur_min, added_t = _parse_clock_minute(disp_clock, status_state)
    m_status: MatchStatus = (
        "live" if status_state == "in" else ("ft" if status_state == "post" else "pre_match")
    )

    h_score = int(str(home_c.get("score") or "0") if str(home_c.get("score") or "0").isdigit() else 0)
    a_score = int(str(away_c.get("score") or "0") if str(away_c.get("score") or "0").isdigit() else 0)

    # Parse keyEvents (Goals, Own Goals, Red Cards, Substitutions)
    evs: list[MatchEvent] = []
    subs: list[dict[str, Any]] = []
    h_reds = 0
    a_reds = 0

    for idx, kev in enumerate(summary.get("keyEvents") or []):
        ktype = ((kev.get("type") or {}).get("text") or "").lower()
        kteam_id = str((kev.get("team") or {}).get("id") or "")
        side: TeamSide = "home" if kteam_id == h_id else "away"
        clk_disp = str((kev.get("clock") or {}).get("displayValue") or "")
        ev_min, ev_add_raw = _parse_clock_minute(clk_disp, "in")
        ev_added = max(0, int(ev_min - 90)) if ev_min > 90 else (ev_add_raw if "+" in clk_disp else 0)
        ev_reg_min = min(90.0, ev_min) if ev_added > 0 and ev_min > 90 else ev_min

        participants = kev.get("participants") or []
        p1_name = (
            ((participants[0].get("athlete") or {}).get("displayName") or "")
            if len(participants) >= 1
            else ""
        )
        p2_name = (
            ((participants[1].get("athlete") or {}).get("displayName") or "")
            if len(participants) >= 2
            else ""
        )

        if ("goal" in ktype or "penalty - scored" in ktype) and "miss" not in ktype and "saved" not in ktype:
            is_og = "own goal" in ktype
            evs.append(
                MatchEvent(
                    id=f"espn-{event_id}-g-{idx}",
                    minute=max(0.0, min(125.0, ev_reg_min)),
                    added_minute=min(25, ev_added),
                    type="goal",
                    team=side,
                    player=f"{p1_name} (OG)" if (is_og and p1_name) else p1_name,
                    detail_vi="Phản lưới" if is_og else "Bàn thắng",
                    detail_en="Own Goal" if is_og else "Goal",
                )
            )
        elif "red card" in ktype or "second yellow" in ktype:
            if side == "home":
                h_reds += 1
            else:
                a_reds += 1
            evs.append(
                MatchEvent(
                    id=f"espn-{event_id}-rc-{idx}",
                    minute=max(0.0, min(125.0, ev_reg_min)),
                    added_minute=min(25, ev_added),
                    type="red_card",
                    team=side,
                    player=p1_name,
                    detail_vi="Thẻ đỏ",
                    detail_en="Red Card",
                )
            )
        elif "substitution" in ktype and (p1_name or p2_name):
            # ESPN keyEvents participants[0] = player coming on, participants[1] = player going off
            subs.append(
                {
                    "minute": round(ev_min, 1),
                    "team": side,
                    "player_in": p1_name,
                    "player_out": p2_name,
                }
            )

    # Parse boxscore team stats
    box_teams = (summary.get("boxscore") or {}).get("teams") or []

    def _box_stat(tid: str, stat_name: str, default: float = 0.0) -> float:
        for bt in box_teams:
            if str((bt.get("team") or {}).get("id") or "") == tid:
                for st in bt.get("statistics") or []:
                    if st.get("name") == stat_name:
                        try:
                            return float(str(st.get("displayValue") or default).replace("%", ""))
                        except ValueError:
                            return default
        return default

    h_poss = max(5.0, min(95.0, _box_stat(h_id, "possessionPct", 50.0)))
    a_poss = round(100.0 - h_poss, 1)
    h_shots = int(_box_stat(h_id, "totalShots", 0.0))
    a_shots = int(_box_stat(a_id, "totalShots", 0.0))
    h_sot = int(_box_stat(h_id, "shotsOnTarget", 0.0))
    a_sot = int(_box_stat(a_id, "shotsOnTarget", 0.0))
    h_cor = int(_box_stat(h_id, "wonCorners", 0.0))
    a_cor = int(_box_stat(a_id, "wonCorners", 0.0))

    # Estimate live xG from real shot quality split when feed lacks per-shot coordinates
    h_xg_est = round(0.30 * h_sot + 0.055 * max(0, h_shots - h_sot), 2)
    a_xg_est = round(0.30 * a_sot + 0.055 * max(0, a_shots - a_sot), 2)

    lam_h0, lam_a0 = _resolve_team_lambdas(
        standings or {},
        h_id,
        h_name,
        a_id,
        a_name,
        league_slug=slug,
        match_date=_espn_date(comp.get("date")),
        neutral_site=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
        home_alt_name=h_tm.get("shortDisplayName"),
        away_alt_name=a_tm.get("shortDisplayName"),
        completed=status_state == "post",
    )

    # Parse real squad rosters (Starting XI + Bench)
    roster_out: list[PlayerProfile] = []
    for r_group in summary.get("rosters") or []:
        side_r: TeamSide = "home" if r_group.get("homeAway") == "home" else "away"
        team_lam = lam_h0 if side_r == "home" else lam_a0
        scale = max(0.65, min(1.85, team_lam / 1.36))
        for p_idx, item in enumerate(r_group.get("roster") or [], 1):
            ath = item.get("athlete") or {}
            pname = ath.get("displayName") or ath.get("shortName") or ""
            if not pname:
                continue
            pid = str(ath.get("id") or f"{side_r}-{p_idx}")
            pos = _normalize_espn_pos((item.get("position") or {}).get("abbreviation") or "MF")
            is_st = bool(item.get("starter", False))
            subbed_out = bool(item.get("subbedOut", False))
            subbed_in = bool(item.get("subbedIn", False))
            on_pitch = (is_st and not subbed_out) or subbed_in
            jersey_raw = str(item.get("jersey") or "")
            jersey = int(jersey_raw) if jersey_raw.isdigit() else None

            # Extract any athlete match/season stats if provided, shrunk with position baseline
            p_stats_map: dict[str, float] = {}
            for st in item.get("stats") or []:
                nm = st.get("name")
                val = st.get("value")
                if nm and isinstance(val, int | float):
                    p_stats_map[nm] = float(val)

            base_xg = {"FW": 0.34, "MF": 0.13, "DF": 0.04, "GK": 0.0}.get(pos, 0.12) * scale
            base_xa = {"FW": 0.17, "MF": 0.16, "DF": 0.06, "GK": 0.01}.get(pos, 0.10) * scale
            base_def = {"GK": 0.09, "DF": 0.17, "MF": 0.09, "FW": -0.04}.get(pos, 0.05)

            sh_in_m = p_stats_map.get("totalShots", 0.0)
            sot_in_m = p_stats_map.get("shotsOnTarget", 0.0)
            live_boost = min(0.22, 0.05 * sot_in_m + 0.02 * sh_in_m)

            roster_out.append(
                PlayerProfile(
                    player_id=f"espn-p-{pid}",
                    name=pname,
                    team=side_r,
                    jersey=jersey,
                    position=pos,  # type: ignore[arg-type]
                    is_starter=is_st,
                    is_on_pitch=on_pitch,
                    minutes_played=cur_min if is_st else (max(5.0, cur_min - 60.0) if subbed_in else 0.0),
                    xg_per90=round(base_xg + live_boost, 3),
                    xa_per90=round(base_xa, 3),
                    defensive_impact_per90=round(base_def, 3),
                    penalty_conversion=0.83 if pos == "FW" else (0.77 if pos == "MF" else 0.68),
                    gk_penalty_save_pct=0.20 if pos == "GK" else 0.05,
                    source="espn",
                )
            )

    total_mins = 120 if cur_min > 96.0 else 90
    is_ko = any(k in slug for k in ("champions", "europa", "cup", "world")) and (
        "final" in ((header.get("season") or {}).get("name") or "").lower() or total_mins == 120
    )

    return ExternalFixtureData(
        match_id=f"espn-{event_id}",
        espn_event_id=event_id,
        league_slug=slug,
        league_vi=lg_vi,
        league_en=lg_en,
        home_team=h_name,
        away_team=a_name,
        home_short=h_short,
        away_short=a_short,
        current_minute=cur_min,
        total_minutes=total_mins,
        added_time=added_t,
        status=m_status,
        state=MatchStateSnapshot(
            home_goals=h_score,
            away_goals=a_score,
            home_reds=h_reds,
            away_reds=a_reds,
        ),
        lambda_home_pre=lam_h0,
        lambda_away_pre=lam_a0,
        events=evs,
        live_stats=LiveTacticalStats(
            home_xg=h_xg_est,
            away_xg=a_xg_est,
            home_shots=h_shots,
            away_shots=a_shots,
            home_sot=h_sot,
            away_sot=a_sot,
            home_big_chances=max(0, h_sot // 2),
            away_big_chances=max(0, a_sot // 2),
            home_possession=h_poss,
            away_possession=a_poss,
            home_dangerous_attacks=h_shots * 4 + h_cor * 3,
            away_dangerous_attacks=a_shots * 4 + a_cor * 3,
            home_corners=h_cor,
            away_corners=a_cor,
        ),
        roster=roster_out,
        substitutions=subs,
        knockout_enabled=is_ko,
    )


async def fetch_espn_match_by_id_or_url(
    event_id_or_url: str,
    force_fresh: bool = False,
) -> ExternalFixtureData | None:
    """
    Universal ESPN Match Importer & Live Poller.

    Caching policy:
    - Finished (`ft`) and scheduled (`pre_match`) fixtures are cached in Redis for 1 hour (`ttl=3600s`).
    - LIVE in-play (`live`) matches are NEVER cached in the 1h store and `force_fresh=True` bypasses cache
      so the 20-second background poller always retrieves real-time scores, red cards, and clock progression.
    """
    eid = extract_espn_event_id(event_id_or_url)
    if not eid:
        return None

    cache_key = f"espn_summary_v3:{eid}"
    if not force_fresh:
        cached = await cache_service.get(cache_key)
        if cached:
            try:
                raw_summary = json.loads(cached)
                async with httpx.AsyncClient(timeout=4.0) as client:
                    slug_c = str(((raw_summary.get("header") or {}).get("league") or {}).get("slug") or "")
                    standings_c = await fetch_league_standings_priors(client, slug_c)
                await _warm_prior_indexes([slug_c])
                parsed_c = parse_espn_summary_payload(eid, raw_summary, standings_c)
                if parsed_c and parsed_c.status != "live":
                    return parsed_c
            except Exception:
                pass

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(f"{ESPN_SITE_BASE}/all/summary", params={"event": eid})
            if resp.status_code != 200:
                return None
            summary = resp.json()
            slug = str(((summary.get("header") or {}).get("league") or {}).get("slug") or "")
            await _warm_prior_indexes([slug])
            standings = await fetch_league_standings_priors(client, slug)
            parsed = parse_espn_summary_payload(eid, summary, standings)
            if parsed is None:
                return None
            # Cache ONLY non-live matches for 1 hour!
            if parsed.status in ("ft", "pre_match"):
                await cache_service.set(cache_key, json.dumps(summary), ttl_seconds=3600)
            return parsed
    except Exception:
        return None


async def fetch_external_live_fixtures(
    leagues: list[str] | None = None,
    date_yyyymmdd: str | None = None,
) -> list[ExternalFixtureData]:
    """
    Fetch real fixtures across Premier League, La Liga, Serie A, Bundesliga, Ligue 1,
    UEFA Champions League, Europa League, Nations League, World Cup Qualifiers & Internationals.
    """
    settings = get_settings()
    fixtures: list[ExternalFixtureData] = []

    # 1. Official API-Football v3 adapter (when configured)
    if settings.football_api_key and not leagues and not date_yyyymmdd:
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
                                ),
                            )
                        )
                    if fixtures:
                        return fixtures
        except Exception:
            pass

    # 2. Expanded Public ESPN Multi-Competition Scoreboard + Standings Priors
    if settings.enable_public_scoreboard:
        selected_slugs = [s for s in (leagues or list(DEFAULT_SYNC_SLUGS)) if s in _COMP_LABELS_BY_SLUG]
        if not selected_slugs:
            selected_slugs = list(DEFAULT_SYNC_SLUGS)

        clean_date = "".join(ch for ch in (date_yyyymmdd or "") if ch.isdigit())
        params_sb = {"dates": clean_date} if len(clean_date) == 8 else {}

        try:
            await _warm_prior_indexes(selected_slugs)
            async with httpx.AsyncClient(timeout=4.5) as client:
                for slug in selected_slugs:
                    lg_vi, lg_en = _COMP_LABELS_BY_SLUG[slug]
                    try:
                        resp = await client.get(f"{ESPN_SITE_BASE}/{slug}/scoreboard", params=params_sb)
                        if resp.status_code != 200:
                            continue
                        data = resp.json()
                    except Exception:
                        continue

                    events_list = data.get("events") or []
                    if not events_list:
                        continue
                    standings = await fetch_league_standings_priors(client, slug)

                    for event in events_list[:4]:
                        eid = str(event.get("id") or "")
                        comp = (event.get("competitions") or [{}])[0]
                        competitors = comp.get("competitors") or []
                        if len(competitors) < 2 or not eid:
                            continue
                        home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
                        away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

                        status_type = ((comp.get("status") or {}).get("type") or {}).get("state", "pre")
                        disp_clock = str((comp.get("status") or {}).get("displayClock") or "0'")
                        minute_val, added_t = _parse_clock_minute(disp_clock, status_type)
                        m_status: MatchStatus = (
                            "live" if status_type == "in" else ("ft" if status_type == "post" else "pre_match")
                        )

                        h_tm = home_c.get("team") or {}
                        a_tm = away_c.get("team") or {}
                        h_id = str(h_tm.get("id") or "")
                        a_id = str(a_tm.get("id") or "")
                        h_team = h_tm.get("shortDisplayName") or h_tm.get("displayName") or "Home"
                        a_team = a_tm.get("shortDisplayName") or a_tm.get("displayName") or "Away"
                        h_abbr = (h_tm.get("abbreviation") or _abbr(h_team))[:4].upper()
                        a_abbr = (a_tm.get("abbreviation") or _abbr(a_team))[:4].upper()

                        # For live matches, enrich immediately via full summary so events & rosters are complete
                        if m_status == "live":
                            rich = await fetch_espn_match_by_id_or_url(eid, force_fresh=True)
                            if rich is not None:
                                fixtures.append(rich)
                                continue

                        lam_h0, lam_a0 = _resolve_team_lambdas(
                            standings,
                            h_id,
                            h_team,
                            a_id,
                            a_team,
                            league_slug=slug,
                            match_date=_espn_date(comp.get("date") or event.get("date")),
                            neutral_site=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
                            home_alt_name=h_tm.get("displayName"),
                            away_alt_name=a_tm.get("displayName"),
                            completed=status_type == "post",
                        )

                        def _stat(comp_obj: dict[str, Any], name: str, default: float = 0.0) -> float:
                            for st in comp_obj.get("statistics") or []:
                                if st.get("name") == name:
                                    try:
                                        return float(st.get("displayValue") or default)
                                    except ValueError:
                                        return default
                            return default

                        h_poss = max(5.0, min(95.0, _stat(home_c, "possessionPct", 50.0)))
                        a_poss = round(100.0 - h_poss, 1)
                        h_shots = int(_stat(home_c, "totalShots", 0))
                        a_shots = int(_stat(away_c, "totalShots", 0))
                        h_sot = int(_stat(home_c, "shotsOnTarget", 0))
                        a_sot = int(_stat(away_c, "shotsOnTarget", 0))

                        fixtures.append(
                            ExternalFixtureData(
                                match_id=f"espn-{eid}",
                                espn_event_id=eid,
                                league_slug=slug,
                                league_vi=lg_vi,
                                league_en=lg_en,
                                home_team=h_team,
                                away_team=a_team,
                                home_short=h_abbr,
                                away_short=a_abbr,
                                current_minute=minute_val,
                                added_time=added_t,
                                status=m_status,
                                lambda_home_pre=lam_h0,
                                lambda_away_pre=lam_a0,
                                state=MatchStateSnapshot(
                                    home_goals=int(home_c.get("score") or 0),
                                    away_goals=int(away_c.get("score") or 0),
                                    home_reds=0,
                                    away_reds=0,
                                ),
                                live_stats=LiveTacticalStats(
                                    home_xg=round(0.30 * h_sot + 0.055 * max(0, h_shots - h_sot), 2),
                                    away_xg=round(0.30 * a_sot + 0.055 * max(0, a_shots - a_sot), 2),
                                    home_shots=h_shots,
                                    away_shots=a_shots,
                                    home_sot=h_sot,
                                    away_sot=a_sot,
                                    home_possession=h_poss,
                                    away_possession=a_poss,
                                ),
                            )
                        )
        except Exception:
            pass

    return fixtures

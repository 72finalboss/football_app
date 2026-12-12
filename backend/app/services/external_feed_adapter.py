"""Universal External Football Feed Adapter: Multi-Competition Sync, Direct ESPN Event/URL Import & Live Polling."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx

from app.config import get_settings
from app.engine.calibration_loader import _FALLBACK_PARAMS, get_calibrated_params
from app.engine.player_profiles import default_profile_fields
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
from app.services.football_data_provider import (
    FD_CODE_TO_SLUG,
    SLUG_TO_FD_CODE,
    default_added_time,
    fetch_football_data_matches,
    parse_football_data_match,
)
from app.services.international_ratings_service import (
    get_cached_international_priors_sync,
    get_international_ratings_index,
    is_national_team_competition,
)
from app.services.live_feed_status import live_feed_status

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
    provider: str = "espn"
    provider_match_id: str = ""
    minute_estimated: bool = False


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


def _espn_went_to_extra_time(status_obj: dict[str, Any], display_clock: str) -> bool:
    """Whether an ESPN match is in (or went to) extra time, read from the feed itself: status.period 3-4 are the
    extra-time halves and 5 the shootout. Without a period, the clock's own notation decides: regulation stoppage is
    written "90'+5'", an extra-time minute as a plain number past 90 ("105'")."""
    period = status_obj.get("period")
    if isinstance(period, int) and not isinstance(period, bool):
        return period >= 3
    clk = (display_clock or "").replace("'", "").strip()
    if "+" in clk:
        clk = clk.split("+", 1)[0]
    digits = "".join(c for c in clk if c.isdigit())
    return bool(digits) and int(digits) > 90


def _parse_clock_minute(display_clock: str, status_state: str) -> tuple[float, int]:
    """Parse ESPN displayClock (e.g. "67'", "45'+3'", "90'+5'") into (minute, expected added time). When the clock
    shows no stoppage figure, the expected second-half stoppage is the calibrated StatsBomb mean."""
    expected = default_added_time()
    clk = (display_clock or "").replace("'", "").strip()
    if "+" in clk:
        parts = clk.split("+", 1)
        base_d = "".join(c for c in parts[0] if c.isdigit())
        add_d = "".join(c for c in parts[1] if c.isdigit())
        base_m = float(base_d) if base_d else 45.0
        extra_m = int(add_d) if add_d else 0
        if base_m >= 90.0:
            return base_m + extra_m, max(expected, extra_m)
        return base_m, expected
    digits = "".join(c for c in clk if c.isdigit())
    if digits:
        return float(digits), expected
    if status_state == "post":
        return 90.0, expected
    return 0.0, expected


class FeedUnavailableError(RuntimeError):
    """The provider refused or failed the request (as opposed to: the match does not exist)."""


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
                    if "gamesPlayed" not in stats_map:
                        continue
                    gp = int(stats_map["gamesPlayed"])
                    # a missing total -> None = an average record in the fitted season model
                    gf = stats_map.get("pointsFor")
                    ga = stats_map.get("pointsAgainst")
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

    h_poss = _box_stat(h_id, "possessionPct", 50.0)
    a_poss = round(100.0 - h_poss, 1)
    h_shots = int(_box_stat(h_id, "totalShots", 0.0))
    a_shots = int(_box_stat(a_id, "totalShots", 0.0))
    h_sot = int(_box_stat(h_id, "shotsOnTarget", 0.0))
    a_sot = int(_box_stat(a_id, "shotsOnTarget", 0.0))
    h_cor = int(_box_stat(h_id, "wonCorners", 0.0))
    a_cor = int(_box_stat(a_id, "wonCorners", 0.0))

    # ESPN summaries carry no xG: it stays 0 and the engine uses the fitted shot-count proxy
    # (calibrated `shot_count_xg_proxy`) from the shot / on-target counts instead.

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

            # ESPN gives no per-90 history: calibrated position baselines and penalty / keeper rates
            base = default_profile_fields(pos)
            sub_on_min = next(
                (float(sb["minute"]) for sb in subs if sb.get("team") == side_r and sb.get("player_in") == pname), None
            )
            if is_st:
                mins_played = cur_min
            elif subbed_in and sub_on_min is not None:
                mins_played = max(0.0, cur_min - sub_on_min)
            else:
                mins_played = 0.0

            roster_out.append(
                PlayerProfile(
                    player_id=f"espn-p-{pid}",
                    name=pname,
                    team=side_r,
                    jersey=jersey,
                    position=pos,  # type: ignore[arg-type]
                    is_starter=is_st,
                    is_on_pitch=on_pitch,
                    minutes_played=mins_played,
                    xg_per90=base["xg_per90"],
                    xa_per90=base["xa_per90"],
                    penalty_conversion=base["penalty_conversion"],
                    gk_penalty_save_pct=base["gk_penalty_save_pct"],
                    source="espn",
                )
            )

    total_mins = 120 if _espn_went_to_extra_time(status_obj, disp_clock) else 90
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
            home_xg=0.0,
            away_xg=0.0,
            home_shots=h_shots,
            away_shots=a_shots,
            home_sot=h_sot,
            away_sot=a_sot,
            home_possession=h_poss,
            away_possession=a_poss,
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
    except httpx.HTTPError as exc:
        live_feed_status.record_error("espn", f"network error: {type(exc).__name__}")
        raise FeedUnavailableError(f"ESPN could not be reached ({type(exc).__name__}).") from exc
    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        msg = _espn_refusal_message(resp.status_code)
        live_feed_status.record_error("espn", msg)
        raise FeedUnavailableError(msg)
    if resp.status_code != 200:
        return None
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            summary = resp.json()
            slug = str(((summary.get("header") or {}).get("league") or {}).get("slug") or "")
            await _warm_prior_indexes([slug])
            standings = await fetch_league_standings_priors(client, slug)
            parsed = parse_espn_summary_payload(eid, summary, standings)
            if parsed is None:
                return None
            live_feed_status.record_ok("espn", 1)
            # Cache ONLY non-live matches for 1 hour!
            if parsed.status in ("ft", "pre_match"):
                await cache_service.set(cache_key, json.dumps(summary), ttl_seconds=3600)
            return parsed
    except Exception:
        return None


def _espn_refusal_message(code: int) -> str:
    if code == 403:
        return "ESPN refused the request (HTTP 403 Access Denied): ESPN blocks requests from this network"
    if code == 429:
        return "ESPN rate-limited the request (HTTP 429)"
    return f"ESPN answered HTTP {code}"


def _parse_yyyymmdd(raw: str | None) -> date | None:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) != 8:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
    except ValueError:
        return None


def football_data_fixture(parsed: dict[str, Any]) -> ExternalFixtureData:
    """football-data.org match (see football_data_provider.parse_football_data_match) -> ExternalFixtureData."""
    slug = parsed["league_slug"]
    lam_h0, lam_a0 = _resolve_team_lambdas(
        {},
        "",
        parsed["home_name"],
        "",
        parsed["away_name"],
        league_slug=slug or None,
        match_date=parsed["kickoff"].date().isoformat(),
        neutral_site=None,
        home_alt_name=parsed["home_short_name"],
        away_alt_name=parsed["away_short_name"],
        completed=parsed["status"] == "ft",
    )
    labels = _COMP_LABELS_BY_SLUG.get(slug)
    name = parsed["competition_name"]
    return ExternalFixtureData(
        match_id=f"fd-{parsed['id']}",
        league_vi=labels[0] if labels else name,
        league_en=labels[1] if labels else name,
        home_team=parsed["home_short_name"],
        away_team=parsed["away_short_name"],
        home_short=parsed["home_tla"] or _abbr(parsed["home_name"]),
        away_short=parsed["away_tla"] or _abbr(parsed["away_name"]),
        current_minute=parsed["minute"],
        added_time=parsed["added_time"],
        status=parsed["status"],
        state=parsed["state"],
        league_slug=slug,
        lambda_home_pre=lam_h0,
        lambda_away_pre=lam_a0,
        knockout_enabled=parsed["knockout"],
        provider="football-data.org",
        provider_match_id=parsed["id"],
        minute_estimated=parsed["minute_estimated"],
    )


async def fetch_football_data_fixtures(
    leagues: list[str] | None = None, on: date | None = None, ids: list[str] | None = None
) -> list[ExternalFixtureData] | None:
    """Fixtures from football-data.org (None when not configured or the request failed)."""
    codes = None
    if leagues:
        codes = sorted({SLUG_TO_FD_CODE[s] for s in leagues if s in SLUG_TO_FD_CODE})
        if not codes:
            return []
    raw = await fetch_football_data_matches(
        date_from=on, date_to=(on + timedelta(days=1)) if on else None, codes=codes, ids=ids
    )
    if raw is None:
        return None
    slugs = sorted({FD_CODE_TO_SLUG[str((m.get("competition") or {}).get("code") or "")] for m in raw
                    if str((m.get("competition") or {}).get("code") or "") in FD_CODE_TO_SLUG})
    await _warm_prior_indexes(slugs)
    now = datetime.now(UTC)
    out = []
    for m in raw:
        parsed = parse_football_data_match(m, now=now)
        if parsed is not None:
            out.append(football_data_fixture(parsed))
    return out


# API-Football league ids of the competitions the prior resolvers know (others get the calibrated average prior)
_API_FOOTBALL_LEAGUE_TO_SLUG: dict[int, str] = {
    39: "eng.1", 40: "eng.2", 140: "esp.1", 135: "ita.1", 78: "ger.1", 61: "fra.1", 88: "ned.1", 94: "por.1",
    179: "sco.1", 144: "bel.1", 203: "tur.1", 2: "uefa.champions", 3: "uefa.europa", 848: "uefa.europa.conf",
    253: "usa.1", 262: "mex.1", 71: "bra.1", 128: "arg.1", 98: "jpn.1",
    1: "fifa.world", 4: "uefa.euro", 5: "uefa.nations", 9: "conmebol.america", 10: "fifa.friendly",
}


async def _fetch_api_football_live() -> list[ExternalFixtureData] | None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                f"{settings.football_api_base_url}/fixtures",
                params={"live": "all"},
                headers={"x-apisports-key": settings.football_api_key},
            )
    except httpx.HTTPError as exc:
        live_feed_status.record_error("api-football", f"network error: {type(exc).__name__}")
        return None
    if resp.status_code != 200:
        live_feed_status.record_error("api-football", f"HTTP {resp.status_code}")
        return None
    items = list(resp.json().get("response") or [])
    slugs = sorted({_API_FOOTBALL_LEAGUE_TO_SLUG[i] for i in
                    (int((it.get("league") or {}).get("id") or -1) for it in items) if i in _API_FOOTBALL_LEAGUE_TO_SLUG})
    await _warm_prior_indexes(slugs)
    out: list[ExternalFixtureData] = []
    for item in items:
        fix = item.get("fixture") or {}
        league = item.get("league") or {}
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        fid = str(fix.get("id", ""))
        h_name = (teams.get("home") or {}).get("name")
        a_name = (teams.get("away") or {}).get("name")
        if not fid or not h_name or not a_name:
            continue
        slug = _API_FOOTBALL_LEAGUE_TO_SLUG.get(int(league.get("id") or -1), "")
        status_info = fix.get("status") or {}
        extra = status_info.get("extra")
        lam_h0, lam_a0 = _resolve_team_lambdas(
            {}, "", h_name, "", a_name, league_slug=slug or None,
            match_date=_espn_date(fix.get("date")), neutral_site=None,
        )
        lg_name = str(league.get("name") or "Football")
        labels = _COMP_LABELS_BY_SLUG.get(slug)
        out.append(
            ExternalFixtureData(
                match_id=f"ext-{fid}",
                league_vi=labels[0] if labels else lg_name,
                league_en=labels[1] if labels else lg_name,
                home_team=h_name,
                away_team=a_name,
                home_short=_abbr(h_name),
                away_short=_abbr(a_name),
                current_minute=float(status_info.get("elapsed") or 0),
                added_time=int(extra) if isinstance(extra, int) and extra >= 0 else default_added_time(),
                status="live",
                state=MatchStateSnapshot(home_goals=int(goals.get("home") or 0), away_goals=int(goals.get("away") or 0)),
                league_slug=slug,
                lambda_home_pre=lam_h0,
                lambda_away_pre=lam_a0,
                provider="api-football",
                provider_match_id=fid,
            )
        )
    live_feed_status.record_ok("api-football", len(out))
    return out


async def _espn_scoreboard_fixtures(slugs: list[str], on: date | None) -> list[ExternalFixtureData]:
    """Public ESPN scoreboards, fetched concurrently; a refusal (e.g. HTTP 403) is recorded, not hidden."""
    params_sb = {"dates": on.strftime("%Y%m%d")} if on else {}
    sem = asyncio.Semaphore(6)
    fixtures: list[ExternalFixtureData] = []
    codes: list[int] = []
    await _warm_prior_indexes(slugs)

    async with httpx.AsyncClient(timeout=6.0) as client:

        async def _one(slug: str) -> None:
            async with sem:
                try:
                    resp = await client.get(f"{ESPN_SITE_BASE}/{slug}/scoreboard", params=params_sb)
                except httpx.HTTPError:
                    codes.append(-1)
                    return
                codes.append(resp.status_code)
                if resp.status_code != 200:
                    return
                try:
                    data = resp.json()
                except ValueError:
                    return
                events_list = data.get("events") or []
                if not events_list:
                    return
                standings = await fetch_league_standings_priors(client, slug)
                for event in events_list:
                    fx = await _espn_scoreboard_event(event, slug, standings)
                    if fx is not None:
                        fixtures.append(fx)

        await asyncio.gather(*(_one(slug) for slug in slugs))

    if any(c == 200 for c in codes):
        live_feed_status.record_ok("espn", len(fixtures))
    elif codes:
        worst = max(set(codes), key=codes.count)
        live_feed_status.record_error(
            "espn", _espn_refusal_message(worst) if worst > 0 else "ESPN could not be reached (network error)"
        )
    return fixtures


async def _espn_scoreboard_event(
    event: dict[str, Any], slug: str, standings: dict[str, TeamSeasonStatsInput]
) -> ExternalFixtureData | None:
    lg_vi, lg_en = _COMP_LABELS_BY_SLUG[slug]
    eid = str(event.get("id") or "")
    comp = (event.get("competitions") or [{}])[0]
    competitors = comp.get("competitors") or []
    if len(competitors) < 2 or not eid:
        return None
    home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    status_type = ((comp.get("status") or {}).get("type") or {}).get("state", "pre")
    disp_clock = str((comp.get("status") or {}).get("displayClock") or "0'")
    minute_val, added_t = _parse_clock_minute(disp_clock, status_type)
    m_status: MatchStatus = "live" if status_type == "in" else ("ft" if status_type == "post" else "pre_match")

    # Live matches: the full summary carries events, cards and rosters
    if m_status == "live":
        try:
            rich = await fetch_espn_match_by_id_or_url(eid, force_fresh=True)
        except FeedUnavailableError:
            rich = None
        if rich is not None:
            return rich

    h_tm = home_c.get("team") or {}
    a_tm = away_c.get("team") or {}
    h_team = h_tm.get("shortDisplayName") or h_tm.get("displayName") or "Home"
    a_team = a_tm.get("shortDisplayName") or a_tm.get("displayName") or "Away"
    lam_h0, lam_a0 = _resolve_team_lambdas(
        standings,
        str(h_tm.get("id") or ""),
        h_team,
        str(a_tm.get("id") or ""),
        a_team,
        league_slug=slug,
        match_date=_espn_date(comp.get("date") or event.get("date")),
        neutral_site=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
        home_alt_name=h_tm.get("displayName"),
        away_alt_name=a_tm.get("displayName"),
        completed=status_type == "post",
    )

    def _stat(comp_obj: dict[str, Any], name: str) -> float | None:
        for st in comp_obj.get("statistics") or []:
            if st.get("name") == name:
                try:
                    return float(st.get("displayValue"))
                except (TypeError, ValueError):
                    return None
        return None

    h_poss = _stat(home_c, "possessionPct")
    h_shots, a_shots = _stat(home_c, "totalShots"), _stat(away_c, "totalShots")
    h_sot, a_sot = _stat(home_c, "shotsOnTarget"), _stat(away_c, "shotsOnTarget")
    live_stats = LiveTacticalStats()
    if h_poss is not None:
        live_stats.home_possession = max(0.0, min(100.0, h_poss))
        live_stats.away_possession = round(100.0 - live_stats.home_possession, 1)
    if h_shots is not None and a_shots is not None:
        live_stats.home_shots, live_stats.away_shots = int(h_shots), int(a_shots)
    if h_sot is not None and a_sot is not None:
        live_stats.home_sot, live_stats.away_sot = int(h_sot), int(a_sot)
    # Scoreboards carry no shot locations, so no xG is derived here (the summary path has real shot data)

    return ExternalFixtureData(
        match_id=f"espn-{eid}",
        espn_event_id=eid,
        league_slug=slug,
        league_vi=lg_vi,
        league_en=lg_en,
        home_team=h_team,
        away_team=a_team,
        home_short=(h_tm.get("abbreviation") or _abbr(h_team))[:4].upper(),
        away_short=(a_tm.get("abbreviation") or _abbr(a_team))[:4].upper(),
        current_minute=minute_val,
        added_time=added_t,
        status=m_status,
        lambda_home_pre=lam_h0,
        lambda_away_pre=lam_a0,
        state=MatchStateSnapshot(
            home_goals=int(home_c.get("score") or 0),
            away_goals=int(away_c.get("score") or 0),
        ),
        live_stats=live_stats,
        provider="espn",
        provider_match_id=eid,
    )


async def fetch_external_live_fixtures(
    leagues: list[str] | None = None,
    date_yyyymmdd: str | None = None,
) -> list[ExternalFixtureData]:
    """
    Real fixtures from every configured provider, in order: football-data.org (token), API-Football (key, live only),
    then the public ESPN scoreboards for competitions the keyed providers do not cover. Provider failures are
    recorded in `live_feed_status` so the app can explain missing live data.
    """
    settings = get_settings()
    on = _parse_yyyymmdd(date_yyyymmdd)
    fixtures: list[ExternalFixtureData] = []
    covered: set[str] = set()

    if settings.football_data_api_token:
        fd = await fetch_football_data_fixtures(leagues, on)
        if fd is not None:
            fixtures.extend(fd)
            covered |= set(FD_CODE_TO_SLUG.values())

    if settings.football_api_key and not leagues and on is None:
        af = await _fetch_api_football_live()
        if af:
            seen = {(f.home_team.lower(), f.away_team.lower()) for f in fixtures}
            fixtures.extend(f for f in af if (f.home_team.lower(), f.away_team.lower()) not in seen)

    if settings.enable_public_scoreboard:
        selected = [s for s in (leagues or list(DEFAULT_SYNC_SLUGS)) if s in _COMP_LABELS_BY_SLUG]
        remaining = [s for s in selected if s not in covered]
        if remaining:
            fixtures.extend(await _espn_scoreboard_fixtures(remaining, on))

    live_feed_status.mark_synced()
    return fixtures

"""External football feed adapter: multi-competition sync, direct ESPN event/URL import and live polling."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.config import get_settings
from app.engine.competitions import (
    COMPETITIONS,
    DEFAULT_SYNC_SLUGS,
    ESPN_SYNC_COMPETITIONS,
    football_data_org_code,
    slug_for_api_football,
)
from app.engine.player_profiles import default_profile_fields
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
from app.services.football_data_provider import (
    default_added_time,
    fetch_football_data_matches,
    parse_football_data_match,
)
from app.services.live_feed_status import live_feed_status
from app.services.prematch_prior import PreMatchPrior, TeamRef, fallback_lambdas, prematch_prior

ESPN_SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
ESPN_STANDINGS_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"

_COMP_LABELS_BY_SLUG: dict[str, tuple[str, str]] = {c.slug: c.labels for c in ESPN_SYNC_COMPETITIONS if c.labels}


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
    lambda_home_pre: float = field(default_factory=lambda: fallback_lambdas()[0])
    lambda_away_pre: float = field(default_factory=lambda: fallback_lambdas()[1])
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


async def parse_espn_summary_payload(
    event_id: str,
    summary: dict[str, Any],
    standings: dict[str, TeamSeasonStatsInput] | None = None,
    prior: PreMatchPrior | None = None,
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

    h_score_raw = str(home_c.get("score") or "0")
    a_score_raw = str(away_c.get("score") or "0")
    h_score = int(h_score_raw) if h_score_raw.isdigit() else 0
    a_score = int(a_score_raw) if a_score_raw.isdigit() else 0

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

    lam_h0, lam_a0 = (
        await (prior or prematch_prior()).resolve(
            slug,
            TeamRef(h_name, h_tm.get("shortDisplayName"), h_id),
            TeamRef(a_name, a_tm.get("shortDisplayName"), a_id),
            _espn_date(comp.get("date")),
            neutral=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
            completed=status_state == "post",
            standings=standings,
        )
    ).lambdas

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
    prior: PreMatchPrior | None = None,
) -> ExternalFixtureData | None:
    """
    Fetch and parse one ESPN match by event id or URL.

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
                parsed_c = await parse_espn_summary_payload(eid, raw_summary, standings_c, prior)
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
            standings = await fetch_league_standings_priors(client, slug)
            parsed = await parse_espn_summary_payload(eid, summary, standings, prior)
            if parsed is None:
                return None
            live_feed_status.record_ok("espn", 1)
            # live matches are never cached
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


async def football_data_fixture(parsed: dict[str, Any], prior: PreMatchPrior | None = None) -> ExternalFixtureData:
    """football-data.org match (see football_data_provider.parse_football_data_match) -> ExternalFixtureData."""
    slug = parsed["league_slug"]
    lam_h0, lam_a0 = (
        await (prior or prematch_prior()).resolve(
            slug or None,
            TeamRef(parsed["home_name"], parsed["home_short_name"]),
            TeamRef(parsed["away_name"], parsed["away_short_name"]),
            parsed["kickoff"].date().isoformat(),
            completed=parsed["status"] == "ft",
        )
    ).lambdas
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
    leagues: list[str] | None = None,
    on: date | None = None,
    ids: list[str] | None = None,
    prior: PreMatchPrior | None = None,
) -> list[ExternalFixtureData] | None:
    """Fixtures from football-data.org (None when not configured or the request failed)."""
    codes = None
    if leagues:
        codes = sorted({c for c in (football_data_org_code(s) for s in leagues) if c})
        if not codes:
            return []
    raw = await fetch_football_data_matches(
        date_from=on, date_to=(on + timedelta(days=1)) if on else None, codes=codes, ids=ids
    )
    if raw is None:
        return None
    now = datetime.now(UTC)
    out = []
    for m in raw:
        parsed = parse_football_data_match(m, now=now)
        if parsed is not None:
            out.append(await football_data_fixture(parsed, prior))
    return out


async def _fetch_api_football_live(prior: PreMatchPrior | None = None) -> list[ExternalFixtureData] | None:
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
        slug = slug_for_api_football(league.get("id")) or ""
        status_info = fix.get("status") or {}
        extra = status_info.get("extra")
        lam_h0, lam_a0 = (
            await (prior or prematch_prior()).resolve(slug or None, h_name, a_name, _espn_date(fix.get("date")))
        ).lambdas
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


async def _espn_scoreboard_fixtures(
    slugs: list[str], on: date | None, prior: PreMatchPrior | None = None
) -> list[ExternalFixtureData]:
    """Public ESPN scoreboards, fetched concurrently; a refusal (e.g. HTTP 403) is recorded, not hidden."""
    params_sb = {"dates": on.strftime("%Y%m%d")} if on else {}
    sem = asyncio.Semaphore(6)
    fixtures: list[ExternalFixtureData] = []
    codes: list[int] = []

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
                    fx = await _espn_scoreboard_event(event, slug, standings, prior)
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
    event: dict[str, Any],
    slug: str,
    standings: dict[str, TeamSeasonStatsInput],
    prior: PreMatchPrior | None = None,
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
            rich = await fetch_espn_match_by_id_or_url(eid, force_fresh=True, prior=prior)
        except FeedUnavailableError:
            rich = None
        if rich is not None:
            return rich

    h_tm = home_c.get("team") or {}
    a_tm = away_c.get("team") or {}
    h_team = h_tm.get("shortDisplayName") or h_tm.get("displayName") or "Home"
    a_team = a_tm.get("shortDisplayName") or a_tm.get("displayName") or "Away"
    lam_h0, lam_a0 = (
        await (prior or prematch_prior()).resolve(
            slug,
            TeamRef(h_team, h_tm.get("displayName"), str(h_tm.get("id") or "")),
            TeamRef(a_team, a_tm.get("displayName"), str(a_tm.get("id") or "")),
            _espn_date(comp.get("date") or event.get("date")),
            neutral=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
            completed=status_type == "post",
            standings=standings,
        )
    ).lambdas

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
    prior: PreMatchPrior | None = None,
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
        fd = await fetch_football_data_fixtures(leagues, on, prior=prior)
        if fd is not None:
            fixtures.extend(fd)
            covered |= {c.slug for c in COMPETITIONS if c.football_data_org}

    if settings.football_api_key and not leagues and on is None:
        af = await _fetch_api_football_live(prior)
        if af:
            seen = {(f.home_team.lower(), f.away_team.lower()) for f in fixtures}
            fixtures.extend(f for f in af if (f.home_team.lower(), f.away_team.lower()) not in seen)

    if settings.enable_public_scoreboard:
        selected = [s for s in (leagues or list(DEFAULT_SYNC_SLUGS)) if s in _COMP_LABELS_BY_SLUG]
        remaining = [s for s in selected if s not in covered]
        if remaining:
            fixtures.extend(await _espn_scoreboard_fixtures(remaining, on, prior))

    live_feed_status.mark_synced()
    return fixtures

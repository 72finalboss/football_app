"""ESPN adapter: the public site API (no key) — scoreboards per competition, match summaries with key events,
box-score statistics and rosters, and league standings for the pre-match prior's standings tier."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import httpx

from app.config import get_settings
from app.engine.competitions import (
    DEFAULT_SYNC_SLUGS,
    ESPN_SYNC_COMPETITIONS,
)
from app.engine.fitted_params import default_added_time
from app.engine.match_timeline import effective_minute
from app.engine.player_profiles import default_profile_fields
from app.schemas.match_schema import (
    CalledOff,
    EventType,
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
    PlayerProfile,
    TeamSeasonStatsInput,
    TeamSide,
)
from app.services.cache_service import cache_service
from app.services.live_feed.fixture import (
    ExternalFixtureData,
    FeedUnavailableError,
    abbr,
    events_add_up,
    final_whistle,
    not_played,
    parse_kickoff,
    score_value,
)
from app.services.live_feed.provider import FixtureListing, ProviderCapabilities
from app.services.prematch_prior import PreMatchPrior, TeamRef, prematch_prior

# ESPN serves its public site API from two hosts, and some networks are refused by one (HTTP 403 Access Denied) while
# the other answers: every request goes through `espn_get`, which falls back to the other host.
ESPN_HOSTS: tuple[str, ...] = ("https://site.api.espn.com", "https://site.web.api.espn.com")
ESPN_SITE_PATH = "/apis/site/v2/sports/soccer"
ESPN_STANDINGS_PATH = "/apis/v2/sports/soccer"
_HOST_REFUSED = frozenset({401, 403})
_preferred_host = ESPN_HOSTS[0]
# Refreshing followed matches: at most this many requests at once, and a poll waits at most this long for them (a
# match that has not answered is left for the next poll, so one slow match does not hold up the others)
REFRESH_CONCURRENCY = 6
REFRESH_DEADLINE_SECONDS = 15.0
STANDINGS_TTL_SECONDS = 3600  # standings, empty ones too (friendlies and some cups have none)
STANDINGS_RETRY_SECONDS = 300  # after a failed standings request
# A live match's summary (events, red cards, substitutions, line-ups) is fetched again once it is this old: every
# third 20-second poll. In between, a poll brings it up to date from the league's scoreboard (clock and statistics,
# one request for all the league's matches) as long as the scoreboard shows the same score and red cards (plan 07,
# item 6, fix 8).
LIVE_SUMMARY_MAX_AGE_SECONDS = 50.0
SCOREBOARD_DEADLINE_SECONDS = 5.0  # a poll waits at most this long for the scoreboards, then fetches summaries
_LIVE_SUMMARY_FORGET_SECONDS = 4 * 3600.0


async def espn_get(client: httpx.AsyncClient, path: str, params: dict[str, str] | None = None) -> httpx.Response:
    """GET `path` (e.g. f"{ESPN_SITE_PATH}/eng.1/scoreboard") from ESPN: first from the host that last answered, then
    from the other one when a host refuses this network (HTTP 401 / 403) or cannot be reached. Returns the last
    answer (a refusal included, so callers can report it); raises the last network error when no host answered."""
    global _preferred_host
    answer: httpx.Response | None = None
    error: httpx.HTTPError | None = None
    for host in (_preferred_host, *(h for h in ESPN_HOSTS if h != _preferred_host)):
        try:
            resp = await client.get(f"{host}{path}", params=params)
        except httpx.HTTPError as exc:
            error = exc
            continue
        answer = resp
        if resp.status_code not in _HOST_REFUSED:
            _preferred_host = host
            return resp
    if answer is not None:
        return answer
    assert error is not None
    raise error

_COMP_LABELS_BY_SLUG: dict[str, tuple[str, str]] = {c.slug: c.labels for c in ESPN_SYNC_COMPETITIONS if c.labels}


@dataclass
class _LiveSummary:
    fixture: ExternalFixtureData  # as parsed from the summary
    fetched: float  # time.monotonic()


_live_summaries: dict[str, _LiveSummary] = {}  # by ESPN event id: the last summary of each live match


def forget_live_summaries() -> None:
    """Forget every remembered live summary, so the next refresh fetches each one (tests)."""
    _live_summaries.clear()


def _remember_live_summary(eid: str, parsed: ExternalFixtureData) -> None:
    now = time.monotonic()
    for old in [k for k, v in _live_summaries.items() if now - v.fetched > _LIVE_SUMMARY_FORGET_SECONDS]:
        del _live_summaries[old]
    if parsed.status == "live":
        _live_summaries[eid] = _LiveSummary(parsed, now)
    else:
        _live_summaries.pop(eid, None)


def _fresh_live_summary(eid: str) -> _LiveSummary | None:
    kept = _live_summaries.get(eid)
    if kept is None or time.monotonic() - kept.fetched > LIVE_SUMMARY_MAX_AGE_SECONDS:
        return None
    return kept


def _competitor_stat(competitor: dict[str, Any], name: str) -> float | None:
    """A scoreboard competitor's statistic (`possessionPct`, `totalShots`, ...), None when absent or not a number."""
    for st in competitor.get("statistics") or []:
        if st.get("name") == name:
            try:
                return float(st.get("displayValue"))
            except (TypeError, ValueError):
                return None
    return None


def _scoreboard_stats(home_c: dict[str, Any], away_c: dict[str, Any], base: LiveTacticalStats) -> LiveTacticalStats:
    """Possession, shots, shots on target and corners of a scoreboard entry; any it lacks stay as in `base`."""
    update: dict[str, Any] = {}
    h_poss = _competitor_stat(home_c, "possessionPct")
    if h_poss is not None:
        update["home_possession"] = max(0.0, min(100.0, h_poss))
        update["away_possession"] = round(100.0 - update["home_possession"], 1)
    for name, field_name in (("totalShots", "shots"), ("shotsOnTarget", "sot"), ("wonCorners", "corners")):
        h, a = _competitor_stat(home_c, name), _competitor_stat(away_c, name)
        if h is not None and a is not None:
            update[f"home_{field_name}"], update[f"away_{field_name}"] = int(h), int(a)
    return base.model_copy(update=update)


def _scoreboard_reds(comp: dict[str, Any], team_id: str) -> int:
    """Red cards of one team listed in a scoreboard entry's `details` (second yellows show as red cards there)."""
    reds = 0
    for d in comp.get("details") or []:
        text = str((d.get("type") or {}).get("text") or "").lower()
        if str((d.get("team") or {}).get("id") or "") == team_id and (
            bool(d.get("redCard")) or "red card" in text or "second yellow" in text
        ):
            reds += 1
    return reds


def scoreboard_events(comp: dict[str, Any], home_id: str, away_id: str, id_prefix: str) -> list[MatchEvent]:
    """The goals and red cards listed in a scoreboard entry's `details`, without those of a shoot-out, classified and
    timed as a summary's key events (`_event_clock`). An own goal is listed under the team credited with it."""
    out: list[MatchEvent] = []
    for i, d in enumerate(comp.get("details") or []):
        clock = str((d.get("clock") or {}).get("displayValue") or "")
        tid = str((d.get("team") or {}).get("id") or "")
        side: TeamSide | None = "home" if tid == home_id else ("away" if tid == away_id else None)
        if d.get("shootout") or not clock or side is None:
            continue
        text = str((d.get("type") or {}).get("text") or "").lower()
        athletes = d.get("athletesInvolved") or []
        player = str(athletes[0].get("displayName") or "") if athletes else ""
        own_goal = bool(d.get("ownGoal")) or "own goal" in text
        if bool(d.get("scoringPlay")) or (
            ("goal" in text or "penalty - scored" in text) and "miss" not in text and "saved" not in text
        ):
            kind: EventType = "goal"
            vi, en = ("Phản lưới", "Own Goal") if own_goal else ("Bàn thắng", "Goal")
            player = f"{player} (OG)" if own_goal and player else player
        elif bool(d.get("redCard")) or "red card" in text or "second yellow" in text:
            kind, vi, en = "red_card", "Thẻ đỏ", "Red Card"
        else:
            continue
        minute, added = _event_clock(clock)
        out.append(
            MatchEvent(
                id=f"{id_prefix}{i}", minute=min(125.0, minute), added_minute=min(30, added), type=kind, team=side,
                player=player, detail_vi=vi, detail_en=en,
            )
        )
    return out


def _shootout_winner(home_c: dict[str, Any], away_c: dict[str, Any]) -> TeamSide | None:
    """The side that won a finished match's penalty shoot-out, by its `shootoutScore` (the `advance` flag is missing in
    one shoot-out of eight); None without a shoot-out."""
    try:
        home, away = float(home_c["shootoutScore"]), float(away_c["shootoutScore"])
    except (KeyError, TypeError, ValueError):
        return None
    return None if home == away else ("home" if home > away else "away")


def _live_from_scoreboard(event: dict[str, Any]) -> ExternalFixtureData | None:
    """A live match's last summary brought up to date from its scoreboard entry: the clock and statistics from the
    scoreboard; events, substitutions, line-ups and the prior from the summary (on-pitch minutes moved on with the
    clock). None, so the summary is fetched, when no summary under `LIVE_SUMMARY_MAX_AGE_SECONDS` old is known or
    the scoreboard shows the match not live, another score, other red cards, extra time the summary did not, or no
    clock."""
    kept = _fresh_live_summary(str(event.get("id") or ""))
    if kept is None:
        return None
    comp = (event.get("competitions") or [{}])[0]
    status = comp.get("status") or {}
    competitors = comp.get("competitors") or []
    if _espn_state(status) != "in" or len(competitors) < 2:
        return None
    home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
    fx = kept.fixture
    seen = (
        score_value(home_c.get("score")),
        score_value(away_c.get("score")),
        _scoreboard_reds(comp, str((home_c.get("team") or {}).get("id") or home_c.get("id") or "")),
        _scoreboard_reds(comp, str((away_c.get("team") or {}).get("id") or away_c.get("id") or "")),
    )
    if seen != (fx.state.home_goals, fx.state.away_goals, fx.state.home_reds, fx.state.away_reds):
        return None
    display_clock = str(status.get("displayClock") or "")
    if (120 if _espn_went_to_extra_time(status, display_clock) else 90) != fx.total_minutes:
        return None
    minute, added = _parse_clock_minute(display_clock, "in", status)
    if minute <= 0.0:
        return None
    gained = max(0.0, minute - fx.current_minute)
    return replace(
        fx,
        current_minute=minute,
        added_time=added,
        state=fx.state.model_copy(),
        live_stats=_scoreboard_stats(home_c, away_c, fx.live_stats),
        events=list(fx.events),
        substitutions=[dict(sub) for sub in fx.substitutions],
        roster=[
            p.model_copy(update={"minutes_played": p.minutes_played + gained}) if p.is_on_pitch else p
            for p in fx.roster
        ],
    )


async def _live_scoreboard_entries(client: httpx.AsyncClient, ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """The scoreboard entries of those `ids` that have a live summary under `LIVE_SUMMARY_MAX_AGE_SECONDS` old, one
    request per league; a league that fails or does not answer within `SCOREBOARD_DEADLINE_SECONDS` is left to the
    summaries."""
    slugs = sorted(
        {kept.fixture.league_slug for eid in ids if (kept := _fresh_live_summary(eid)) and kept.fixture.league_slug}
    )
    if not slugs:
        return {}

    async def board(slug: str) -> list[dict[str, Any]]:
        try:
            resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard")
        except httpx.HTTPError:
            return []
        if resp.status_code != 200:
            return []
        try:
            data = resp.json()
        except ValueError:
            return []
        events = data.get("events") if isinstance(data, dict) else None
        return [e for e in events or [] if isinstance(e, dict)]

    tasks = [asyncio.create_task(board(slug)) for slug in slugs]
    done, pending = await asyncio.wait(tasks, timeout=SCOREBOARD_DEADLINE_SECONDS)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    wanted = set(ids)
    out: dict[str, dict[str, Any]] = {}
    for task in done:
        if task.exception() is None:
            for event in task.result():
                eid = str(event.get("id") or "")
                if eid in wanted:
                    out[eid] = event
    return out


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


def _espn_went_to_extra_time(status_obj: dict[str, Any], display_clock: str, max_event_period: int = 0) -> bool:
    """Whether an ESPN match is in (or went to) extra time, read from the feed itself: status.period 3-4 are the
    extra-time halves and 5 the shootout. A finished match's summary carries no period and no clock: its status
    name (STATUS_FINAL_AET / STATUS_FINAL_PEN) or its key events' periods tell instead. Without any of these, the
    clock's own notation decides: regulation stoppage is written "90'+5'", an extra-time minute as a plain number
    past 90 ("105'")."""
    period = status_obj.get("period")
    if isinstance(period, int) and not isinstance(period, bool):
        return period >= 3
    type_name = str((status_obj.get("type") or {}).get("name") or "").upper()
    if type_name.endswith(("_AET", "_PEN")) or max_event_period >= 3:
        return True
    clk = (display_clock or "").replace("'", "").strip()
    if "+" in clk:
        clk = clk.split("+", 1)[0]
    digits = "".join(c for c in clk if c.isdigit())
    return bool(digits) and int(digits) > 90


def _parse_clock_minute(
    display_clock: str, status_state: str, status: dict[str, Any] | None = None
) -> tuple[float, int]:
    """Parse ESPN displayClock (e.g. "67'", "45'+3'", "90'+5'") into (minute, expected added time). When the clock
    shows no stoppage figure, the expected second-half stoppage is the calibrated StatsBomb mean.

    A live match whose clock shows no number ("HT") takes its minute from `status` (plan 07, item 1, step 4): 45' at
    halftime, otherwise ESPN's `status.clock` in seconds, which counts regular time only (it stays at 5400 through
    second-half stoppage). Without either it reads 0'; the ingestor then keeps a tracked match at its last minute."""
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
    if status_state == "in" and status:
        if str((status.get("type") or {}).get("name") or "").upper() == "STATUS_HALFTIME":
            return 45.0, expected
        seconds = status.get("clock")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > 0:
            return float(seconds) / 60.0, expected
    return 0.0, expected


def _called_off(status_obj: dict[str, Any]) -> CalledOff | None:
    """Why a match ended without being completed (state "post" with completed false), None for any other match."""
    typ = status_obj.get("type") or {}
    if str(typ.get("state") or "").lower() != "post" or typ.get("completed") is not False:
        return None
    name = str(typ.get("name") or "").upper()
    if name == "STATUS_ABANDONED":
        return "abandoned"
    return "postponed" if name == "STATUS_POSTPONED" else "cancelled"


def _espn_state(status_obj: dict[str, Any]) -> str:
    """ESPN's status state ("pre" / "in" / "post"). A match called off (`_called_off`) reads as not played yet, so it
    never shows as a finished 0-0."""
    return "pre" if _called_off(status_obj) else str((status_obj.get("type") or {}).get("state") or "pre").lower()


# ESPN's cups the engine can tell the qualification odds of: a level tie goes to extra time and penalties
_KNOCKOUT_SLUG_WORDS = ("champions", "europa", "cup", "world")
# the African and Concacaf club cups decide a tie level on aggregate by away goals (they end at full time, e.g. the
# 2025 CAF semi-final Al Ahly - Sundowns): not modelled
_AWAY_GOALS_SLUG_PREFIXES = ("caf.", "concacaf.")
# tournaments that play extra time from their first knockout round on (all 51 level matches of nine editions of 2021-26;
# not for third place in the Africa Cup). Others go straight to penalties in a round of 16: the Under-17 World Cup, the
# Leagues Cup
_EXTRA_TIME_TOURNAMENTS = frozenset({"fifa.world", "fifa.cwc", "uefa.euro", "caf.nations", "afc.asian.cup", "afc.champions"})


def _aggregate(comp: dict[str, Any], competitor: dict[str, Any]) -> int | None:
    """A competitor's `aggregateScore`: its own, or the one in the match's `series` (a list in a summary)."""
    series = comp.get("series") or []
    team_id = str((competitor.get("team") or {}).get("id") or competitor.get("id") or "")
    same_side = [
        c for s in (series if isinstance(series, list) else [series]) for c in s.get("competitors") or []
        if str(c.get("id") or "") == team_id
    ]
    for side in (competitor, *same_side):
        try:
            return int(side["aggregateScore"])
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _first_leg(
    comp: dict[str, Any], home_c: dict[str, Any], away_c: dict[str, Any], summary: dict[str, Any] | None = None
) -> tuple[int, int] | None:
    """The first leg's goals (this match's home side first) when `comp` is a second leg; None for any other match, and
    when ESPN's answer leaves a doubt. The aggregate is the first leg's score before kick-off, and both legs' together
    after full time (348 ties of 2024-26). In between it may not count this leg's goals yet, so the first leg is the
    meeting at the other ground, in the summary's head-to-head list, that fits it."""
    if (comp.get("leg") or {}).get("value") != 2:
        return None
    agg_h, agg_a = _aggregate(comp, home_c), _aggregate(comp, away_c)
    if agg_h is None or agg_a is None:
        return None
    goals = score_value(home_c.get("score")), score_value(away_c.get("score"))
    without_this = agg_h - goals[0], agg_a - goals[1]
    if goals == (0, 0) or _espn_state(comp.get("status") or {}) == "post":
        return without_this if min(without_this) >= 0 else None
    home_id = str((home_c.get("team") or {}).get("id") or home_c.get("id") or "")
    for meeting in (e for s in (summary or {}).get("seasonseries") or [] for e in s.get("events") or []):
        sides = {str(c.get("homeAway")): c for c in meeting.get("competitors") or []}
        there, here = sides.get("home") or {}, sides.get("away") or {}
        if str((here.get("team") or {}).get("id") or "") == home_id and (meeting.get("statusType") or {}).get("completed"):
            score = score_value(here.get("score")), score_value(there.get("score"))
            if score in (without_this, (agg_h, agg_a)):
                return score
    return None


def _knockout(
    slug: str, round_name: str, comp: dict[str, Any], total_minutes: int, first_leg: tuple[int, int] | None
) -> bool:
    """Whether the match's qualification odds can be told. In a two-leg tie, whatever its round is called: in the second
    leg, with the first one's score known. A single match: from the quarter-finals on (in `_EXTRA_TIME_TOURNAMENTS` from
    the round of 32 or 16 on), or once it is in extra time."""
    tournament = slug in _EXTRA_TIME_TOURNAMENTS
    if not tournament and not any(w in slug for w in _KNOCKOUT_SLUG_WORDS):
        return False
    if comp.get("leg"):
        return first_leg is not None and not slug.startswith(_AWAY_GOALS_SLUG_PREFIXES)
    round_name = round_name.lower()
    return "final" in round_name or (tournament and "round of" in round_name) or total_minutes == 120


def _final_clock(display_clock: str, shown_minute: float, total_minutes: int, last_event_minute: float) -> tuple[float, int]:
    """(minute, stoppage) where a finished match's clock stopped: the clock ESPN shows (a summary often shows none),
    or its last key event (ESPN logs the final whistle, e.g. "End Regular Time", as one), never before the end of
    regulation. The stoppage is what was played: the match is over, so no expected stoppage is left to come."""
    shown = shown_minute if any(c.isdigit() for c in display_clock or "") else 0.0
    return final_whistle(total_minutes, max(shown, last_event_minute))


def _event_clock(display_clock: str) -> tuple[float, int]:
    """A key event's clock as written: "67'" -> (67, 0), "45'+2'" -> (45, 2), "90'+3'" -> (90, 3), "105'+1'" ->
    (105, 1), "120'+2'" -> (120, 2), "105'" -> (105, 0). Placing it on the match clock (stoppage before the final
    period stays at that period's end) is `match_timeline.effective_minute`'s job, given the match length."""
    clk = (display_clock or "").replace("'", "").strip()
    base, _, extra = clk.partition("+")
    base_d = "".join(c for c in base if c.isdigit())
    add_d = "".join(c for c in extra if c.isdigit())
    return (float(base_d) if base_d else 0.0), (int(add_d) if add_d else 0)


def _normalize_espn_pos(pos_abbr: str) -> str:
    p = (pos_abbr or "").upper().split("-")[0]  # "CD-L": the left one of two centre-backs
    if p in ("G", "GK"):
        return "GK"
    if p in ("D", "DF", "CB", "LB", "RB", "CD", "SW", "LWB", "RWB"):
        return "DF"
    if p in ("F", "FW", "ST", "CF", "LF", "RF", "LW", "RW"):
        return "FW"
    return "MF"


async def fetch_league_standings_priors(
    client: httpx.AsyncClient,
    league_slug: str,
) -> dict[str, TeamSeasonStatsInput]:
    """
    Fetch and cache league standings (MP, GF, GA) for Empirical-Bayes pre-match priors: an answer for an hour, even
    an empty one (friendlies and some cups have no standings), a failure for five minutes, so a match's refresh does
    not ask for them every time.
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
    ttl = STANDINGS_RETRY_SECONDS
    try:
        resp = await espn_get(client, f"{ESPN_STANDINGS_PATH}/{league_slug}/standings")
        if resp.status_code == 200:
            ttl = STANDINGS_TTL_SECONDS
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
    except Exception:
        out = {}
    await cache_service.set(cache_key, json.dumps({k: v.model_dump() for k, v in out.items()}), ttl_seconds=ttl)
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
    h_short = (h_tm.get("abbreviation") or abbr(h_name))[:4].upper()
    a_short = (a_tm.get("abbreviation") or abbr(a_name))[:4].upper()

    league_info = header.get("league") or {}
    slug = str(league_info.get("slug") or "")
    raw_lg_name = league_info.get("name") or "Live Football"
    lg_vi, lg_en = _COMP_LABELS_BY_SLUG.get(slug, (f"{raw_lg_name} · ESPN", f"{raw_lg_name} · ESPN"))

    status_obj = comp.get("status") or {}
    status_state = _espn_state(status_obj)
    disp_clock = str(status_obj.get("displayClock") or "")
    cur_min, added_t = _parse_clock_minute(disp_clock, status_state, status_obj)
    m_status: MatchStatus = (
        "live" if status_state == "in" else ("ft" if status_state == "post" else "pre_match")
    )

    h_score = score_value(home_c.get("score"))
    a_score = score_value(away_c.get("score"))
    key_periods = [((k.get("period") or {}).get("number")) for k in summary.get("keyEvents") or []]
    max_period = max((p for p in key_periods if isinstance(p, int) and not isinstance(p, bool)), default=0)
    total_mins = 120 if _espn_went_to_extra_time(status_obj, disp_clock, max_period) else 90

    evs: list[MatchEvent] = []
    subs: list[dict[str, Any]] = []
    h_reds = 0
    a_reds = 0
    last_key_minute = 0.0

    for idx, kev in enumerate(summary.get("keyEvents") or []):
        ktype = ((kev.get("type") or {}).get("text") or "").lower()
        kteam_id = str((kev.get("team") or {}).get("id") or "")
        side: TeamSide = "home" if kteam_id == h_id else "away"
        clk_disp = str((kev.get("clock") or {}).get("displayValue") or "")
        ev_min, ev_added = _event_clock(clk_disp)
        ev_min, ev_added = min(125.0, ev_min), min(25, ev_added)
        if clk_disp:
            last_key_minute = max(last_key_minute, effective_minute(ev_min, ev_added, total_mins))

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
                    minute=ev_min,
                    added_minute=ev_added,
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
                    minute=ev_min,
                    added_minute=ev_added,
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
                    "minute": round(effective_minute(ev_min, ev_added, total_mins), 1),
                    "team": side,
                    "player_in": p1_name,
                    "player_out": p2_name,
                }
            )

    if m_status == "ft":
        cur_min, added_t = _final_clock(disp_clock, cur_min, total_mins, last_key_minute)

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

    est = await (prior or prematch_prior()).resolve(
        slug,
        TeamRef(h_name, h_tm.get("shortDisplayName"), h_id),
        TeamRef(a_name, a_tm.get("shortDisplayName"), a_id),
        _espn_date(comp.get("date")),
        neutral=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
        completed=status_state == "post",
        standings=standings,
    )
    lam_h0, lam_a0 = est.lambdas

    roster_out: list[PlayerProfile] = []
    for r_group in summary.get("rosters") or []:
        side_r: TeamSide = "home" if r_group.get("homeAway") == "home" else "away"
        for p_idx, item in enumerate(r_group.get("roster") or [], 1):
            ath = item.get("athlete") or {}
            pname = ath.get("displayName") or ath.get("shortName") or ""
            if not pname:
                continue
            pid = str(ath.get("id") or f"{side_r}-{p_idx}")
            # a substitute's position is "SUB": where they play is not given
            pos_abbr = str((item.get("position") or {}).get("abbreviation") or "")
            pos_known = pos_abbr.upper() not in ("", "SUB")
            pos = _normalize_espn_pos(pos_abbr)
            is_st = bool(item.get("starter", False))
            subbed_out = bool(item.get("subbedOut", False))
            subbed_in = bool(item.get("subbedIn", False))
            on_pitch = (is_st and not subbed_out) or subbed_in
            jersey_raw = str(item.get("jersey") or "")
            jersey = int(jersey_raw) if jersey_raw.isdigit() else None

            # ESPN gives no per-90 history: calibrated position baselines and penalty / keeper rates
            base = default_profile_fields(pos if pos_known else None)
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
                    position_known=pos_known,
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

    first_leg = _first_leg(comp, home_c, away_c, summary)
    fx = ExternalFixtureData(
        match_id=f"espn-{event_id}",
        espn_event_id=event_id,
        provider_match_id=event_id,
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
        prior=est.info(),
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
        knockout_enabled=_knockout(slug, (header.get("season") or {}).get("name") or "", comp, total_mins, first_leg),
        first_leg=first_leg,
        shootout_winner=_shootout_winner(home_c, away_c) if m_status == "ft" else None,
        home_alt_name=str(h_tm.get("shortDisplayName") or ""),
        away_alt_name=str(a_tm.get("shortDisplayName") or ""),
        kickoff=parse_kickoff(comp.get("date")),
    )
    why = _called_off(status_obj)
    return not_played(fx, why) if why else fx


async def fetch_espn_match_by_id_or_url(
    event_id_or_url: str,
    force_fresh: bool = False,
    prior: PreMatchPrior | None = None,
    client: httpx.AsyncClient | None = None,
) -> ExternalFixtureData | None:
    """
    Fetch and parse one ESPN match by event id or URL (through `client` when given, so a poll's requests share its
    connections).

    Caching policy:
    - Finished (`ft`) and scheduled (`pre_match`) fixtures are cached in Redis for 1 hour (`ttl=3600s`).
    - LIVE in-play (`live`) matches are NEVER cached in the 1h store and `force_fresh=True` bypasses cache
      so the 20-second background poller always retrieves real-time scores, red cards, and clock progression.
    """
    eid = extract_espn_event_id(event_id_or_url)
    if not eid:
        return None
    if client is None:
        async with httpx.AsyncClient(timeout=6.0) as own:
            return await _fetch_espn_match(eid, force_fresh, prior, own)
    return await _fetch_espn_match(eid, force_fresh, prior, client)


async def _fetch_espn_match(
    eid: str, force_fresh: bool, prior: PreMatchPrior | None, client: httpx.AsyncClient
) -> ExternalFixtureData | None:
    cache_key = f"espn_summary_v3:{eid}"
    if not force_fresh:
        cached = await cache_service.get(cache_key)
        if cached:
            try:
                raw_summary = json.loads(cached)
                slug_c = str(((raw_summary.get("header") or {}).get("league") or {}).get("slug") or "")
                standings_c = await fetch_league_standings_priors(client, slug_c)
                parsed_c = await parse_espn_summary_payload(eid, raw_summary, standings_c, prior)
                if parsed_c and parsed_c.status != "live":
                    return parsed_c
            except Exception:
                pass

    try:
        resp = await espn_get(client, f"{ESPN_SITE_PATH}/all/summary", params={"event": eid})
    except httpx.HTTPError as exc:
        raise FeedUnavailableError(f"ESPN could not be reached ({type(exc).__name__}).") from exc
    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        raise FeedUnavailableError(_espn_refusal_message(resp.status_code))
    if resp.status_code != 200:
        return None
    try:
        summary = resp.json()
        slug = str(((summary.get("header") or {}).get("league") or {}).get("slug") or "")
        standings = await fetch_league_standings_priors(client, slug)
        parsed = await parse_espn_summary_payload(eid, summary, standings, prior)
        if parsed is None:
            return None
        _remember_live_summary(eid, parsed)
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


async def _espn_scoreboard_fixtures(
    slugs: list[str], on: date | None, prior: PreMatchPrior | None = None
) -> FixtureListing:
    """Public ESPN scoreboards, fetched concurrently, and the leagues that answered (a league that failed is left to
    the next provider); a refusal of every league (e.g. HTTP 403) raises, so it is recorded, not hidden."""
    params_sb = {"dates": on.strftime("%Y%m%d")} if on else {}
    sem = asyncio.Semaphore(6)
    summaries = asyncio.Semaphore(REFRESH_CONCURRENCY)
    fixtures: list[ExternalFixtureData] = []
    codes: list[int] = []
    answered: set[str] = set()

    async with httpx.AsyncClient(timeout=6.0) as client:

        async def _one(slug: str) -> None:
            async with sem:
                try:
                    resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard", params=params_sb)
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
                answered.add(slug)
                events_list = data.get("events") or []
                if not events_list:
                    return
                standings = await fetch_league_standings_priors(client, slug)
                got = await asyncio.gather(
                    *(_espn_scoreboard_event(event, slug, standings, prior, client, summaries) for event in events_list)
                )
                fixtures.extend(fx for fx in got if fx is not None)

        await asyncio.gather(*(_one(slug) for slug in slugs))

    if codes and not any(c == 200 for c in codes):
        worst = max(set(codes), key=codes.count)
        raise FeedUnavailableError(
            _espn_refusal_message(worst) if worst > 0 else "ESPN could not be reached (network error)"
        )
    return FixtureListing(fixtures, frozenset(answered))


async def _espn_scoreboard_event(
    event: dict[str, Any],
    slug: str,
    standings: dict[str, TeamSeasonStatsInput],
    prior: PreMatchPrior | None = None,
    client: httpx.AsyncClient | None = None,
    summaries: asyncio.Semaphore | None = None,
) -> ExternalFixtureData | None:
    lg_vi, lg_en = _COMP_LABELS_BY_SLUG[slug]
    eid = str(event.get("id") or "")
    comp = (event.get("competitions") or [{}])[0]
    competitors = comp.get("competitors") or []
    if len(competitors) < 2 or not eid:
        return None
    home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

    status_type = _espn_state(comp.get("status") or {})
    disp_clock = str((comp.get("status") or {}).get("displayClock") or "")
    minute_val, added_t = _parse_clock_minute(disp_clock, status_type, comp.get("status") or {})
    m_status: MatchStatus = "live" if status_type == "in" else ("ft" if status_type == "post" else "pre_match")
    total_mins = 120 if _espn_went_to_extra_time(comp.get("status") or {}, disp_clock) else 90
    h_tm = home_c.get("team") or {}
    a_tm = away_c.get("team") or {}
    state = MatchStateSnapshot(home_goals=score_value(home_c.get("score")), away_goals=score_value(away_c.get("score")))
    listed: list[MatchEvent] = []
    if m_status == "ft":
        # the entry lists a finished match's goals and red cards (some, mostly friendlies, only a part or none)
        h_id, a_id = (str(tm.get("id") or c.get("id") or "") for tm, c in ((h_tm, home_c), (a_tm, away_c)))
        with_reds = state.model_copy(
            update={"home_reds": _scoreboard_reds(comp, h_id), "away_reds": _scoreboard_reds(comp, a_id)}
        )
        found = scoreboard_events(comp, h_id, a_id, f"espn-{eid}-d-")
        if events_add_up(found, with_reds):
            state, listed = with_reds, found
        last_event = max((effective_minute(e.minute, e.added_minute, total_mins) for e in listed), default=0.0)
        minute_val, added_t = _final_clock(disp_clock, minute_val, total_mins, last_event)

    # Live matches: the full summary carries events, cards and rosters (a recent one is brought up to date instead)
    if m_status == "live":
        current = _live_from_scoreboard(event)
        if current is not None:
            return current
        try:
            async with summaries or asyncio.Semaphore(1):
                rich = await fetch_espn_match_by_id_or_url(eid, force_fresh=True, prior=prior, client=client)
        except FeedUnavailableError:
            rich = None
        if rich is not None:
            return rich

    h_team = h_tm.get("shortDisplayName") or h_tm.get("displayName") or "Home"
    a_team = a_tm.get("shortDisplayName") or a_tm.get("displayName") or "Away"
    est = await (prior or prematch_prior()).resolve(
        slug,
        TeamRef(h_team, h_tm.get("displayName"), str(h_tm.get("id") or "")),
        TeamRef(a_team, a_tm.get("displayName"), str(a_tm.get("id") or "")),
        _espn_date(comp.get("date") or event.get("date")),
        neutral=comp.get("neutralSite") if isinstance(comp.get("neutralSite"), bool) else None,
        completed=status_type == "post",
        standings=standings,
    )
    lam_h0, lam_a0 = est.lambdas

    live_stats = _scoreboard_stats(home_c, away_c, LiveTacticalStats())
    # Scoreboards carry no shot locations, so no xG is derived here (the summary path has real shot data)

    first_leg = _first_leg(comp, home_c, away_c)
    fx = ExternalFixtureData(
        match_id=f"espn-{eid}",
        espn_event_id=eid,
        league_slug=slug,
        league_vi=lg_vi,
        league_en=lg_en,
        home_team=h_team,
        away_team=a_team,
        home_short=(h_tm.get("abbreviation") or abbr(h_team))[:4].upper(),
        away_short=(a_tm.get("abbreviation") or abbr(a_team))[:4].upper(),
        current_minute=minute_val,
        total_minutes=total_mins,
        added_time=added_t,
        status=m_status,
        lambda_home_pre=lam_h0,
        prior=est.info(),
        lambda_away_pre=lam_a0,
        state=state,
        events=listed,
        live_stats=live_stats,
        provider="espn",
        provider_match_id=eid,
        home_alt_name=str(h_tm.get("displayName") or ""),
        away_alt_name=str(a_tm.get("displayName") or ""),
        kickoff=parse_kickoff(comp.get("date") or event.get("date")),
        events_known=False,  # no substitutions or roster, and no events of a match in play
        shootout_winner=_shootout_winner(home_c, away_c) if m_status == "ft" else None,
        knockout_enabled=_knockout(slug, str(comp.get("altGameNote") or ""), comp, total_mins, first_leg),
        first_leg=first_leg,
    )
    why = _called_off(comp.get("status") or {})
    return not_played(fx, why) if why else fx


class EspnProvider:
    """ESPN as a `LiveFeedProvider`; also imports any ESPN match by event id or URL."""

    name = "espn"
    capabilities = ProviderCapabilities(
        label="ESPN",
        full_detail=True,
        competitions=frozenset(_COMP_LABELS_BY_SLUG),
        default_competitions=DEFAULT_SYNC_SLUGS,
    )

    def __init__(self, prior: PreMatchPrior | None = None) -> None:
        self.prior = prior

    def configured(self) -> bool:
        return get_settings().enable_public_scoreboard

    async def list_fixtures(self, competitions: Sequence[str] | None, on: date | None) -> FixtureListing:
        return await _espn_scoreboard_fixtures(list(competitions or DEFAULT_SYNC_SLUGS), on, self.prior)

    async def refresh(self, ids: Sequence[str]) -> list[ExternalFixtureData]:
        """The matches as they stand: a live match with a summary under `LIVE_SUMMARY_MAX_AGE_SECONDS` old is brought
        up to date from its league's scoreboard when that shows the same score and red cards; any other match's
        summary is fetched, `REFRESH_CONCURRENCY` at a time over one connection pool. A match that has not answered
        within `REFRESH_DEADLINE_SECONDS` (scoreboards included) is skipped this time. Raises when none answered
        because ESPN refused or could not be reached."""
        if not ids:
            return []
        sem = asyncio.Semaphore(REFRESH_CONCURRENCY)
        async with httpx.AsyncClient(timeout=6.0) as client:
            boards = asyncio.create_task(_live_scoreboard_entries(client, ids))

            async def one(eid: str) -> ExternalFixtureData | None:
                if _fresh_live_summary(eid) is not None:  # only these wait for the scoreboards
                    entry = (await asyncio.shield(boards)).get(eid)
                    current = _live_from_scoreboard(entry) if entry is not None else None
                    if current is not None:
                        return current
                async with sem:
                    return await fetch_espn_match_by_id_or_url(eid, force_fresh=True, prior=self.prior, client=client)

            tasks = [asyncio.create_task(one(eid)) for eid in ids]
            done, pending = await asyncio.wait(tasks, timeout=REFRESH_DEADLINE_SECONDS)
            for task in (*pending, boards):
                task.cancel()
            await asyncio.gather(*pending, boards, return_exceptions=True)
        out: list[ExternalFixtureData] = []
        refusals: list[str] = []
        for task in tasks:
            if task not in done:
                continue
            exc = task.exception()
            if isinstance(exc, FeedUnavailableError):
                refusals.append(str(exc))
            elif exc is None and task.result() is not None:
                out.append(task.result())  # type: ignore[arg-type]
        if not out and refusals:
            raise FeedUnavailableError(refusals[-1])
        if not out and pending:
            raise FeedUnavailableError(f"ESPN did not answer within {REFRESH_DEADLINE_SECONDS:.0f} s")
        return out

    async def fetch_match(self, event_id_or_url: str, force_fresh: bool = False) -> ExternalFixtureData | None:
        return await fetch_espn_match_by_id_or_url(event_id_or_url, force_fresh=force_fresh, prior=self.prior)

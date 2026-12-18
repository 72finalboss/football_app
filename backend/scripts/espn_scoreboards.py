"""ESPN's monthly scoreboards of the competitions the app follows, cached in `backend/.espn_replay_cache/` (one request
per competition and month returns all of its matches; files already there are kept).

Two readers:
- the fit (`fit_and_backtest.py`): from the finished matches of season 2024/25 (`STOPPAGE_FIT_MONTHS`), the
  second-half stoppage played (each match's final clock) for the served stoppage table, when the goals came
  (`goal_timing`) for the served goal-timing shares, and the league fixtures (`alias_fixtures`) that teach the club
  ratings ESPN's team names (plan 07, item 12);
- the holdout report (`holdout_report.py`): the feed replay (`REPLAY_FIRST_MONTH` .. `REPLAY_LAST_MONTH`), which
  checks both on the later months only.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.engine.club_ratings import ALL_DIVISIONS  # noqa: E402
from app.engine.competitions import ESPN_SYNC_COMPETITIONS, club_division  # noqa: E402
from app.schemas.match_schema import MatchEvent  # noqa: E402
from app.services.live_feed.espn import ESPN_SITE_PATH, _event_clock, espn_get  # noqa: E402
from app.services.prospective_ledger import ScoreboardFixture, parse_scoreboard_events, regulation_result  # noqa: E402

CACHE = BACKEND / ".espn_replay_cache"
REPLAY_FIRST_MONTH = (2024, 8)
REPLAY_LAST_MONTH = (2026, 6)
# the served second-half stoppage table is fitted on season 2024/25; the feed replay's stoppage checkpoints use only
# the matches after it
STOPPAGE_FIT_FIRST_MONTH = (2024, 8)
STOPPAGE_FIT_LAST_MONTH = (2025, 7)

_FINAL_CLOCK = re.compile(r"90'\+(\d+)'")


def months(first: tuple[int, int], last: tuple[int, int]) -> list[str]:
    """`YYYYMM` of every month from `first` to `last`, both included."""
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


STOPPAGE_FIT_MONTHS: tuple[str, ...] = tuple(months(STOPPAGE_FIT_FIRST_MONTH, STOPPAGE_FIT_LAST_MONTH))


async def collect(slugs: Sequence[str], months_: Sequence[str], cache: Path = CACHE) -> Counter[str]:
    """Download each competition's ESPN scoreboard of each month into `cache`; files already there are kept."""
    sem = asyncio.Semaphore(4)

    async def one(client: httpx.AsyncClient, slug: str, ym: str) -> str:
        path = cache / slug / f"{ym}.json"
        if path.exists():
            return "cached"
        async with sem:
            try:
                resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard", params={"dates": ym, "limit": 500})
            except httpx.HTTPError:
                return "unreachable"
        if resp.status_code != 200:
            return f"http_{resp.status_code}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.text, encoding="utf-8")
        return "downloaded"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        return Counter(await asyncio.gather(*(one(client, s, ym) for s in slugs for ym in months_)))


def ensure_cached(months_: Sequence[str], cache: Path = CACHE) -> Counter[str]:
    """`collect` for every followed competition (only missing files are downloaded)."""
    return asyncio.run(collect([c.slug for c in ESPN_SYNC_COMPETITIONS], months_, cache))


def scoreboard_files(months_: Iterable[str], cache: Path = CACHE) -> list[Path]:
    """The cached scoreboards of these months, every competition."""
    wanted = set(months_)
    return [p for p in sorted(cache.glob("*/*.json")) if p.stem in wanted]


def final_stoppage(event: dict[str, Any]) -> float | None:
    """Second-half stoppage played in a finished ESPN match, from its final clock "90'+k'". The clock shows the
    minute under way, so k - 1 < stoppage <= k: the midpoint, k - 0.5. (Checked on Euro 2024 and Copa America 2024:
    of 73 matches with a final clock past 90', StatsBomb's stoppage was within k - 1 .. k, to a few seconds, in 72;
    the midpoint is 0.1 minute above it on average.)
    None when the match is not finished, went to extra time, or shows "90'" (no stoppage recorded)."""
    status = event.get("status") or {}
    if not (status.get("type") or {}).get("completed"):
        return None
    m = _FINAL_CLOCK.fullmatch(str(status.get("displayClock") or ""))
    if m is None or int(m.group(1)) < 1:
        return None
    return int(m.group(1)) - 0.5


def final_stoppages(months_: Iterable[str], cache: Path = CACHE) -> dict[str, float]:
    """`final_stoppage` of every finished match of these months, by ESPN event id (a match listed by two
    competitions or months counts once)."""
    out: dict[str, float] = {}
    for path in scoreboard_files(months_, cache):
        for event in json.loads(path.read_text(encoding="utf-8")).get("events") or []:
            s = final_stoppage(event)
            if s is not None:
                out.setdefault(str(event.get("id")), s)
    return out


def regulation_events(event: dict[str, Any], home_id: str, away_id: str) -> list[MatchEvent] | None:
    """The goals and red cards of regulation time (stoppage included) in an ESPN scoreboard event's `details`,
    classified and timed as the app does for key events (`espn._event_clock`; own goals are listed under the team
    credited with them). None when the event has no `details`."""
    comp = (event.get("competitions") or [{}])[0]
    if "details" not in comp:
        return None
    out: list[MatchEvent] = []
    for i, d in enumerate(comp.get("details") or []):
        if d.get("shootout"):
            continue
        clock = str((d.get("clock") or {}).get("displayValue") or "")
        minute, added = _event_clock(clock)
        if not clock or minute > 90.0:
            continue  # extra time or a shoot-out: after the 90' result
        tid = str((d.get("team") or {}).get("id") or "")
        side = "home" if tid == home_id else ("away" if tid == away_id else None)
        if side is None:
            continue
        text = str((d.get("type") or {}).get("text") or "").lower()
        if bool(d.get("scoringPlay")) or (
            ("goal" in text or "penalty - scored" in text) and "miss" not in text and "saved" not in text
        ):
            kind = "goal"
        elif bool(d.get("redCard")) or "red card" in text or "second yellow" in text:
            kind = "red_card"
        else:
            continue
        out.append(MatchEvent(id=f"r{i}", minute=minute, added_minute=added, type=kind, team=side))  # type: ignore[arg-type]
    return out


@dataclass(frozen=True)
class RegulationMatch:
    """A finished match whose scoreboard details give its 90' score."""

    fixture: ScoreboardFixture
    result: tuple[int, int]
    events: tuple[MatchEvent, ...]


def regulation_match(slug: str, event: dict[str, Any]) -> RegulationMatch | str:
    """The finished match of one scoreboard event, or why it is left out: "unparsed", "not_finished_or_no_90_score",
    "no_details" or "details_do_not_give_the_score" (its listed goals don't add up to its 90' score)."""
    parsed = parse_scoreboard_events(slug, {"events": [event]})
    if not parsed:
        return "unparsed"
    fx = parsed[0]
    res = regulation_result(fx)
    if res is None:
        return "not_finished_or_no_90_score"
    evs = regulation_events(event, fx.home_id, fx.away_id)
    if evs is None:
        return "no_details"
    goals = (
        sum(1 for e in evs if e.type == "goal" and e.team == "home"),
        sum(1 for e in evs if e.type == "goal" and e.team == "away"),
    )
    if goals != (res[0], res[1]):
        return "details_do_not_give_the_score"
    return RegulationMatch(fx, (res[0], res[1]), tuple(evs))


def goal_band(e: MatchEvent) -> int | str:
    """Where a goal falls, as the fit bins StatsBomb goals: "stoppage_1h" (45'+k), "stoppage_2h" (90'+k), or the
    5-minute band 0..17 of regular time. A goal at "67'" was scored at 66:xx, so it is placed at 66.5'."""
    if e.minute >= 90.0 and e.added_minute > 0:
        return "stoppage_2h"
    if e.minute == 45.0 and e.added_minute > 0:
        return "stoppage_1h"
    return min(17, max(0, int((e.minute - 0.5) // 5.0)))


def goal_timing(months_: Iterable[str], cache: Path = CACHE) -> dict[str, Any]:
    """When the goals came in the finished matches of these months whose details give their 90' score and whose final
    clock records the second-half stoppage (each match once): goals per 5-minute band of regular time, in first-half
    and in second-half stoppage, and the mean second-half stoppage played (`final_stoppage`)."""
    bins = np.zeros(18, dtype=np.float64)
    stop_1h = stop_2h = 0.0
    played: dict[str, float] = {}
    for path in scoreboard_files(months_, cache):
        for event in json.loads(path.read_text(encoding="utf-8")).get("events") or []:
            eid = str(event.get("id"))
            stoppage = final_stoppage(event)
            if eid in played or stoppage is None:
                continue
            match = regulation_match(path.parent.name, event)
            if isinstance(match, str):
                continue
            played[eid] = stoppage
            for e in match.events:
                if e.type != "goal":
                    continue
                band = goal_band(e)
                if band == "stoppage_1h":
                    stop_1h += 1.0
                elif band == "stoppage_2h":
                    stop_2h += 1.0
                else:
                    bins[int(band)] += 1.0
    return {
        "bins_5m": bins,
        "stop_1h_goals": stop_1h,
        "stop_2h_goals": stop_2h,
        "mean_stoppage_2h": float(np.mean(list(played.values()))) if played else 0.0,
        "n_matches": len(played),
    }


def alias_fixtures(
    months_: Iterable[str], cache: Path = CACHE, *, display: bool = False
) -> list[tuple[date, str, str, int, int, str | None]]:
    """The finished domestic-league matches of these months as (date, home, away, home goals, away goals, football-data
    division): what `club_ratings.learn_aliases_from_fixtures` matches against the league results to learn which club
    each of ESPN's names is. ESPN's short names (what the app tries first), or with `display` its full names. Each
    match once; cups are left out (the league results don't have their matches)."""
    out: dict[str, tuple[date, str, str, int, int, str | None]] = {}
    for path in scoreboard_files(months_, cache):
        division = club_division(path.parent.name)
        if division not in ALL_DIVISIONS:
            continue
        for fx in parse_scoreboard_events(path.parent.name, json.loads(path.read_text(encoding="utf-8"))):
            res = regulation_result(fx)
            home = (fx.home_alt_name if display else fx.home_name) or ""
            away = (fx.away_alt_name if display else fx.away_name) or ""
            if res is None or not home.strip() or not away.strip():
                continue
            out.setdefault(fx.event_id, (fx.kickoff_utc.date(), home, away, res[0], res[1], division))
    return list(out.values())

"""One match's timeline: when the goals, red cards and shots happened, and how many passes, final-third entries and
corners each minute had, on one match clock. It answers `state_at(t)` and `live_stats_at(t)` the same way for the
fit (StatsBomb events), the bundled and imported replays (the same events, through the same parser) and the live app
(feed events, logged shots), so the features the in-play model is fitted on are the features it is served.

Match clock (the one effective-minute rule): stoppage time before the final period stays at that period's end
(45+2' -> 45'; in a 120-minute match also 90+3' -> 90' and 105+1' -> 105'); stoppage time in the final period runs on
(90+3' -> 93', 120+2' -> 122'). An event is stored as (minute, added_minute); `effective_minute` places it.

The final period's stoppage a match still being played is expected to have (`expected_stoppage`) is the one rule for
feed matches and replays alike: it always ends after the current minute, so only a final whistle settles a result.

Live statistics at minute t use only what had happened by t:
- shots at or before t: xG, shots in the last 10', xG decayed with 5' and 15' time constants, box shots in the last 15'
  (StatsBomb's box: x >= 102 of 120, 18 <= y <= 62 of 80);
- the per-minute counts of the whole minutes up to t (minute k holds the clock interval (k-1, k]): possession = pass
  share, field tilt = home share of final-third entries (a pass or carry from x < 80 to x >= 80 of 120) over the last
  15 minutes (None when the source has no per-minute counts).
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.engine.fitted_params import StoppageRemaining, default_added_time, get_fitted_params
from app.schemas.analytics_schema import ShotEvent
from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot, TeamSide

SHOT_WINDOW_MIN = 10.0
XG_FAST_DECAY_MIN = 5.0
XG_SLOW_DECAY_MIN = 15.0
BOX_WINDOW_MIN = 15.0
TILT_WINDOW_MIN = 15

# StatsBomb pitch (120 x 80, attacking towards x = 120) and the app's 0..100 pitch (home attacks towards x = 100)
FINAL_THIRD_X = 80.0
BOX_X_PCT = 102.0 * 100.0 / 120.0
BOX_Y_PCT = (18.0 * 100.0 / 80.0, 62.0 * 100.0 / 80.0)
_PERIOD_END = {1: 45.0, 2: 90.0, 3: 105.0, 4: 120.0}
_MAX_CLOCK_MINUTE = 128  # the latest whole minute a match's added time is counted to
_COUNT_KEYS = ("h_passes", "a_passes", "h_f3", "a_f3", "h_cor", "a_cor")


def field_tilt_share(home_entries: float, away_entries: float) -> float:
    """Home share of final-third entries in the window; 0.5 (no edge) when there were none."""
    tot = float(home_entries) + float(away_entries)
    return float(home_entries) / tot if tot > 0 else 0.5


def effective_minute(minute: float, added_minute: int, regulation_minutes: int) -> float:
    """Where an event stored as (minute, added_minute) sits on the match clock."""
    return float(minute) if minute < regulation_minutes else float(minute) + float(added_minute)


def _interp(x: float, xs: Sequence[float], ys: Sequence[float]) -> float:
    """Piecewise-linear y(x) through (xs, ys), flat beyond the ends (the offline engine computes it the same way)."""
    if x <= xs[0]:
        return float(ys[0])
    if x >= xs[-1]:
        return float(ys[-1])
    j = bisect_right(xs, x) - 1
    slope = (ys[j + 1] - ys[j]) / (xs[j + 1] - xs[j])
    return slope * (x - xs[j]) + ys[j]


def expected_stoppage(
    minute: float,
    regulation_minutes: int,
    at_least: int = 0,
    *,
    era: tuple[float, StoppageRemaining] | None = None,
) -> int:
    """The final period's stoppage (whole minutes) expected at `minute` of a match still being played:
    - before the period's end, the calibrated mean (`default_added_time`);
    - once stoppage is under way, the stoppage played plus the fitted time still to come given that much played
      (`stoppage_2h_remaining`, linear between whole minutes), rounded, and always ending after `minute`, so a match
      still being played is never settled;
    - at least `at_least`, a feed's own stoppage figure.
    Extra time uses the second-half table too (no extra-time stoppage is fitted). `era`: (mean, table) of another
    period instead of the served ones (the fit's training matches, played when stoppage was shorter)."""
    mean, table = era if era is not None else (None, get_fitted_params().stoppage_2h_remaining)
    played = float(minute) - float(regulation_minutes)
    if played < 0.0:
        expected = default_added_time() if mean is None else round(mean)
    else:
        remaining = _interp(played, table.played_min, table.expected_remaining_min)
        expected = max(round(played + remaining), math.floor(played) + 1)
    return max(int(expected), int(at_least))


def on_clock(events: Iterable[MatchEvent], regulation_minutes: int) -> list[MatchEvent]:
    """The events with minute + added_minute equal to their effective minute (stoppage before the final period folded
    into its period's end), the form the ribbon, markers and the frontend read."""
    return [
        ev.model_copy(update={"added_minute": 0}) if ev.minute < regulation_minutes and ev.added_minute > 0 else ev
        for ev in events
    ]


def statsbomb_clock(period: int, raw_minute: float, regulation_minutes: int) -> tuple[float, int]:
    """(minute, added_minute) of a StatsBomb event at `raw_minute` (minute + second / 60) of `period`."""
    end = _PERIOD_END.get(period)
    final_period = period == 4 or (period == 2 and regulation_minutes == 90)
    if end is None or raw_minute <= end or final_period:
        return raw_minute, 0
    return end, max(1, math.ceil(raw_minute - end))


@dataclass(frozen=True)
class TimelineShot:
    minute: float
    team: TeamSide
    xg: float
    in_box: bool
    on_target: bool


def _in_box(team: TeamSide, x: float, y: float) -> bool:
    in_x = x >= BOX_X_PCT if team == "home" else x <= 100.0 - BOX_X_PCT
    return in_x and BOX_Y_PCT[0] <= y <= BOX_Y_PCT[1]


@dataclass
class MatchTimeline:
    regulation_minutes: int = 90
    goals: list[tuple[float, TeamSide]] = field(default_factory=list)
    reds: list[tuple[float, TeamSide]] = field(default_factory=list)
    shots: list[TimelineShot] = field(default_factory=list)
    counts: dict[int, dict[str, int]] = field(default_factory=dict)  # whole minute k -> counts in (k-1, k]

    @classmethod
    def from_feed(
        cls,
        events: Sequence[MatchEvent],
        shots: Sequence[ShotEvent] = (),
        minute_counts: Mapping[Any, Mapping[str, Any]] | None = None,
        regulation_minutes: int = 90,
    ) -> MatchTimeline:
        """From the app's events (goals, red cards), shots and per-minute counts (`minute_telemetry`)."""
        goals: list[tuple[float, TeamSide]] = []
        reds: list[tuple[float, TeamSide]] = []
        for ev in events:
            t = effective_minute(ev.minute, ev.added_minute, regulation_minutes)
            if ev.type == "goal":
                goals.append((t, ev.team))
            elif ev.type == "red_card":
                reds.append((t, ev.team))
        return cls(
            regulation_minutes=regulation_minutes,
            goals=sorted(goals, key=lambda g: g[0]),
            reds=sorted(reds, key=lambda r: r[0]),
            shots=sorted(
                (
                    TimelineShot(s.minute, s.team, s.xg, _in_box(s.team, s.x, s.y), s.outcome in ("goal", "saved"))
                    for s in shots
                ),
                key=lambda s: s.minute,
            ),
            counts={int(k): {key: int(v.get(key, 0)) for key in _COUNT_KEYS} for k, v in (minute_counts or {}).items()},
        )

    def state_at(self, minute: float, inclusive: bool = True) -> MatchStateSnapshot:
        """Score and red cards at `minute` (events at exactly `minute` count unless `inclusive` is False)."""

        def happened(t: float) -> bool:
            return t <= minute + 1e-9 if inclusive else t < minute - 1e-9

        return MatchStateSnapshot(
            home_goals=sum(1 for t, side in self.goals if side == "home" and happened(t)),
            away_goals=sum(1 for t, side in self.goals if side == "away" and happened(t)),
            home_reds=sum(1 for t, side in self.reds if side == "home" and happened(t)),
            away_reds=sum(1 for t, side in self.reds if side == "away" and happened(t)),
        )

    def live_stats_at(self, minute: float) -> LiveTacticalStats:
        """The live statistics at `minute` (see the module docstring)."""
        t = float(minute)
        sh = [s for s in self.shots if s.minute <= t + 1e-9]
        out: dict[str, Any] = {}
        for side, p in (("home", "home"), ("away", "away")):
            mine = [s for s in sh if s.team == side]
            out[f"{p}_xg"] = sum(s.xg for s in mine)
            out[f"{p}_shots"] = len(mine)
            out[f"{p}_sot"] = sum(1 for s in mine if s.on_target)
            out[f"{p}_shots_10m"] = sum(1 for s in mine if t - s.minute < SHOT_WINDOW_MIN)
            out[f"{p}_xg_5m_decay"] = sum(s.xg * math.exp(-(t - s.minute) / XG_FAST_DECAY_MIN) for s in mine)
            out[f"{p}_xg_15m_decay"] = sum(s.xg * math.exp(-(t - s.minute) / XG_SLOW_DECAY_MIN) for s in mine)
            out[f"{p}_box_shots_15m"] = sum(1 for s in mine if t - s.minute <= BOX_WINDOW_MIN and s.in_box)

        whole = int(math.floor(t + 1e-9))
        played = [self.counts[k] for k in range(1, whole + 1) if k in self.counts]
        h_p = sum(c["h_passes"] for c in played)
        a_p = sum(c["a_passes"] for c in played)
        h_poss = h_p / (h_p + a_p) * 100.0 if (h_p + a_p) > 0 else 50.0
        tilt: float | None = None
        if self.counts:
            recent = [self.counts[k] for k in range(max(1, whole - (TILT_WINDOW_MIN - 1)), whole + 1) if k in self.counts]
            tilt = field_tilt_share(sum(c["h_f3"] for c in recent), sum(c["a_f3"] for c in recent))
        return LiveTacticalStats(
            **out,
            home_possession=h_poss,
            away_possession=100.0 - h_poss,
            home_corners=sum(c["h_cor"] for c in played),
            away_corners=sum(c["a_cor"] for c in played),
            home_field_tilt_15m=tilt,
        )


@dataclass
class StatsBombFeed:
    """A StatsBomb match as the app's feed: what a bundle stores and `MatchTimeline.from_feed` reads."""

    regulation_minutes: int
    added_time: int
    events: list[MatchEvent]
    shots: list[ShotEvent]
    substitutions: list[dict[str, Any]]
    shootout_takers: dict[str, list[str]]
    minute_counts: dict[int, dict[str, int]]
    shootout_winner: TeamSide | None = None

    def timeline(self) -> MatchTimeline:
        return MatchTimeline.from_feed(self.events, self.shots, self.minute_counts, self.regulation_minutes)

    def bundle_fields(self) -> dict[str, Any]:
        """The timeline fields of a bundle JSON (what a replay's `ManagedMatch` reads back)."""
        return {
            "total_minutes": self.regulation_minutes,
            "added_time": self.added_time,
            "events": [ev.model_dump(mode="json") for ev in self.events],
            "shots": [sh.model_dump(mode="json") for sh in self.shots],
            "substitutions": self.substitutions,
            "shootout_takers": self.shootout_takers,
            "shootout_winner": self.shootout_winner,
            "minute_telemetry": {str(k): v for k, v in self.minute_counts.items()},
        }


def _card(e: dict[str, Any]) -> str:
    return ((e.get("foul_committed") or {}).get("card") or (e.get("bad_behaviour") or {}).get("card") or {}).get(
        "name", ""
    )


def listed_team_names(match: Mapping[str, Any]) -> dict[int, str]:
    """Team id -> name in StatsBomb's match list, for a match of that list."""
    sides = ((match[f"{side}_team"], side) for side in ("home", "away"))
    return {team[f"{side}_team_id"]: team[f"{side}_team_name"] for team, side in sides if f"{side}_team_id" in team}


def use_listed_team_names(evs: Iterable[dict[str, Any]], names: Mapping[int, str]) -> None:
    """Rename the events' teams, in place, as the match list has them. Some event files spell a club differently (the
    list's SC Delhi is their Hyderabad), and everything that reads events tells the two teams apart by name."""
    for e in evs:
        team = e.get("team") or {}
        if team.get("id") in names:
            team["name"] = names[team["id"]]


def parse_statsbomb_events(evs: Sequence[dict[str, Any]], home_team: str, away_team: str, id_prefix: str) -> StatsBombFeed:
    """The one StatsBomb event parser (the fit, the bundled replays and catalog imports). Minutes are kept to 0.01',
    pitch positions to 0.01 and xG to 4 decimals, the precision the bundles store."""
    regulation = 120 if any(int(e.get("period", 1)) in (3, 4) for e in evs) else 90
    last_minute = regulation
    events: list[MatchEvent] = []
    shots: list[ShotEvent] = []
    subs: list[dict[str, Any]] = []
    takers: dict[str, list[str]] = {"home": [], "away": []}
    shootout_goals = {"home": 0, "away": 0}
    counts: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(_COUNT_KEYS, 0))

    for pos, e in enumerate(evs):
        idx = e.get("index", pos)  # StatsBomb's own event sequence number (stable ids)
        period = int(e.get("period", 1))
        side: TeamSide = "home" if (e.get("team") or {}).get("name", "") == home_team else "away"
        etype = e["type"]["name"]
        if period == 5:
            if etype == "Shot" and "player" in e:
                takers[side].append(e["player"]["name"])
                shootout_goals[side] += e["shot"]["outcome"]["name"] == "Goal"
            continue

        clock, added = statsbomb_clock(period, float(e.get("minute", 0)) + float(e.get("second", 0)) / 60.0, regulation)
        bucket = max(1, math.ceil(clock))
        last_minute = max(last_minute, min(_MAX_CLOCK_MINUTE, math.ceil(clock)))
        minute = round(clock, 2)
        pre = "h" if side == "home" else "a"

        if etype in ("Pass", "Carry"):
            body = e.get("pass" if etype == "Pass" else "carry") or {}
            loc, end = e.get("location"), body.get("end_location")
            if etype == "Pass":
                counts[bucket][f"{pre}_passes"] += 1
                if (body.get("type") or {}).get("name") == "Corner":
                    counts[bucket][f"{pre}_cor"] += 1
            if loc and end and float(loc[0]) < FINAL_THIRD_X <= float(end[0]):
                counts[bucket][f"{pre}_f3"] += 1
        elif etype == "Substitution" and "player" in e:
            subs.append(
                {
                    "minute": round(clock, 1),
                    "team": side,
                    "player_out": e["player"]["name"],
                    "player_in": ((e.get("substitution") or {}).get("replacement") or {}).get("name", ""),
                }
            )
        elif etype == "Own Goal Against":
            scorer = "away" if side == "home" else "home"
            events.append(
                MatchEvent(
                    id=f"{id_prefix}-og-{idx}", minute=minute, added_minute=added, type="goal", team=scorer,
                    player=f"{(e.get('player') or {}).get('name', 'Own Goal')} (OG)",
                    detail_vi="Phản lưới nhà", detail_en="Own Goal",
                )
            )
        elif etype in ("Foul Committed", "Bad Behaviour"):
            card = _card(e)
            if "Red" in card or "Second Yellow" in card:
                events.append(
                    MatchEvent(
                        id=f"{id_prefix}-rc-{idx}", minute=minute, added_minute=added, type="red_card", team=side,
                        player=(e.get("player") or {}).get("name", ""), detail_vi=card, detail_en=card,
                    )
                )
        elif etype == "Shot":
            sh = e["shot"]
            loc = e.get("location") or [108.0, 40.0]
            x = float(loc[0]) * 100.0 / 120.0
            y = float(loc[1]) * 100.0 / 80.0
            if side == "away":
                x, y = 100.0 - x, 100.0 - y
            out_raw = sh["outcome"]["name"].lower()
            outcome = (
                "goal" if out_raw == "goal"
                else "saved" if out_raw in ("saved", "saved to post")
                else "blocked" if out_raw == "blocked"
                else "off_target"
            )
            bpart = (sh.get("body_part") or {}).get("name", "Right Foot")
            xg = round(float(sh["statsbomb_xg"]), 4)
            player = (e.get("player") or {}).get("name", "")
            shots.append(
                ShotEvent(
                    id=f"{id_prefix}-sh-{idx}", minute=minute, team=side, player=player,
                    x=max(0.5, min(99.5, round(x, 2))), y=max(0.5, min(99.5, round(y, 2))), xg=xg, outcome=outcome,
                    body_part=bpart.lower().replace(" ", "_"), is_header="Head" in bpart,
                    is_set_piece=(sh.get("type") or {}).get("name", "Open Play") != "Open Play",
                    under_pressure=bool(e.get("under_pressure", False)), xg_source="statsbomb",
                )
            )
            if outcome == "goal":
                events.append(
                    MatchEvent(
                        id=f"{id_prefix}-g-{idx}", minute=minute, added_minute=added, type="goal", team=side,
                        player=player, detail_vi=f"xG {xg:.2f} ({bpart})", detail_en=f"xG {xg:.2f} ({bpart})",
                    )
                )

    pens_h, pens_a = shootout_goals["home"], shootout_goals["away"]
    return StatsBombFeed(
        regulation_minutes=regulation,
        added_time=max(0, last_minute - regulation),
        events=events,
        shots=shots,
        substitutions=subs,
        shootout_takers=takers,
        minute_counts=dict(sorted(counts.items())),
        shootout_winner=None if pens_h == pens_a else ("home" if pens_h > pens_a else "away"),
    )

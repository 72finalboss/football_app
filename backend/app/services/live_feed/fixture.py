"""What every live-feed provider adapter returns: one fixture as the app will manage it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from app.engine.competitions import by_slug
from app.schemas.match_schema import (
    CalledOff,
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
    PlayerProfile,
    PreMatchPriorInfo,
    TeamSide,
)
from app.services.prematch_prior import fallback_lambdas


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
    prior: PreMatchPriorInfo | None = None
    events: list[MatchEvent] = field(default_factory=list)
    live_stats: LiveTacticalStats = field(default_factory=LiveTacticalStats)
    roster: list[PlayerProfile] = field(default_factory=list)
    substitutions: list[dict[str, Any]] = field(default_factory=list)
    # a knockout match whose qualification odds can be told (a first leg's cannot: the second is still to come)
    knockout_enabled: bool = False
    # a second leg: the first leg's goals, those of this match's home side first (None: any other match, or not known)
    first_leg: tuple[int, int] | None = None
    provider: str = "espn"
    provider_match_id: str = ""
    minute_estimated: bool = False
    # the feed's other spelling of each team ("Manchester United FC" / "Man United"), to recognise the same match
    # listed by two feeds (`LiveFeed.sync`)
    home_alt_name: str = ""
    away_alt_name: str = ""
    kickoff: datetime | None = None
    # False: the fixture carries the score and clock but not the match's events, cards or roster (score-only feeds,
    # ESPN's scoreboard entry when its summary failed); it then never replaces what the match already knows. `events`
    # is then empty, or the goals and red cards of a finished match as the feed lists them, adding up to `state`
    events_known: bool = True
    shootout: bool = False  # play is over and a penalty shoot-out decides the tie (the score is the final one)
    shootout_winner: TeamSide | None = None  # the side that won a finished match's penalty shoot-out
    suspended: bool = False  # play is suspended: the clock stands still
    called_off: CalledOff | None = None  # why the match is not played (on) as listed (see `not_played`)
    # the (home, away) team keys this fixture matches by across feeds, set by `LiveFeed.sync`
    identity: frozenset[tuple[str, str]] = frozenset()


def events_add_up(events: Iterable[MatchEvent], state: MatchStateSnapshot) -> bool:
    """Whether the goals and red cards among `events` are exactly those of `state`."""
    n = Counter((e.type, e.team) for e in events)
    return (n["goal", "home"], n["goal", "away"], n["red_card", "home"], n["red_card", "away"]) == (
        state.home_goals, state.away_goals, state.home_reds, state.away_reds,
    )


def not_played(fx: ExternalFixtureData, why: CalledOff) -> ExternalFixtureData:
    """`fx`, called off (`called_off`): a match still to play, never a finished one, with nothing of what was played of
    it (a match list that followed it in play keeps that itself)."""
    return replace(
        fx, status="pre_match", current_minute=0.0, state=MatchStateSnapshot(), events=[], live_stats=LiveTacticalStats(),
        called_off=why,
    )


def parse_kickoff(raw: Any) -> datetime | None:
    """A feed's ISO 8601 kick-off time ("2026-12-16T18:00Z", "...+00:00") in UTC; None if absent or malformed."""
    try:
        when = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC)


class FeedUnavailableError(RuntimeError):
    """The provider refused or failed the request (as opposed to: the match does not exist)."""


def abbr(team_name: str) -> str:
    letters = "".join(ch for ch in team_name if ch.isalpha())
    return (letters[:3] or team_name[:3] or "FC").upper()


def competition_labels(slug: str | None, name: str) -> tuple[str, str]:
    """(Vietnamese, English) league label: the competition table's, else the feed's own competition name."""
    comp = by_slug(slug)
    return comp.labels if comp is not None and comp.labels else (name, name)


def final_whistle(total_minutes: int, minute: float) -> tuple[float, int]:
    """(minute, stoppage) of a finished match whose clock stopped at `minute`: never before the end of its length,
    and the stoppage is what was played (none known: none), so the model has nothing left to play and the result
    reads as settled."""
    end = max(float(total_minutes), float(minute))
    return end, int(round(end - total_minutes))


def score_value(raw: Any) -> int:
    """A feed's score field as goals: digits only ("2", 2); anything else (missing, "", "1 (4)") counts as 0."""
    txt = str(raw if raw is not None else "").strip()
    return int(txt) if txt.isdigit() else 0

"""What every live-feed provider adapter returns: one fixture as the app will manage it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.engine.competitions import by_slug
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
    PlayerProfile,
    PreMatchPriorInfo,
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
    knockout_enabled: bool = False
    provider: str = "espn"
    provider_match_id: str = ""
    minute_estimated: bool = False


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

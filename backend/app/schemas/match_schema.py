"""Pydantic v2 schemas for matches, events, 11x11 score matrices, ribbons, tactical stats, and knockout config."""

from typing import Literal

from pydantic import BaseModel, Field

MatchMode = Literal["live", "replay", "custom", "external"]
EventType = Literal["goal", "red_card"]
TeamSide = Literal["home", "away"]
MatchStatus = Literal["pre_match", "live", "paused", "ft"]
ShotOutcome = Literal["goal", "saved", "blocked", "off_target"]


class MatchEvent(BaseModel):
    """Single timeline event (Goal or Red Card) during a match."""

    id: str
    minute: float = Field(..., ge=0.0, le=130.0)
    added_minute: int = Field(default=0, ge=0, le=30)
    type: EventType
    team: TeamSide
    player: str = ""
    detail_vi: str = ""
    detail_en: str = ""


class MatchStateSnapshot(BaseModel):
    """Observable match state S(t) = (g_H, g_A, r_H, r_A) at minute t."""

    home_goals: int = Field(default=0, ge=0)
    away_goals: int = Field(default=0, ge=0)
    home_reds: int = Field(default=0, ge=0, le=5)
    away_reds: int = Field(default=0, ge=0, le=5)


class LiveTacticalStats(BaseModel):
    """Live in-play match telemetry powering Empirical-Bayes scoring-rate adaptation."""

    home_xg: float = Field(default=0.0, ge=0.0, le=15.0)
    away_xg: float = Field(default=0.0, ge=0.0, le=15.0)
    home_shots: int = Field(default=0, ge=0, le=60)
    away_shots: int = Field(default=0, ge=0, le=60)
    home_sot: int = Field(default=0, ge=0, le=40)
    away_sot: int = Field(default=0, ge=0, le=40)
    home_big_chances: int = Field(default=0, ge=0, le=20)
    away_big_chances: int = Field(default=0, ge=0, le=20)
    home_possession: float = Field(default=50.0, ge=5.0, le=95.0)
    away_possession: float = Field(default=50.0, ge=5.0, le=95.0)
    home_dangerous_attacks: int = Field(default=0, ge=0, le=250)
    away_dangerous_attacks: int = Field(default=0, ge=0, le=250)
    home_corners: int = Field(default=0, ge=0, le=30)
    away_corners: int = Field(default=0, ge=0, le=30)


class KnockoutConfig(BaseModel):
    """Single-leg or 2-leg aggregate knockout settings (Extra Time + Penalties)."""

    enabled: bool = False
    is_two_leg: bool = False
    first_leg_home_goals: int = Field(default=0, ge=0, le=15)
    first_leg_away_goals: int = Field(default=0, ge=0, le=15)
    home_penalty_skill: float = Field(default=0.515, ge=0.25, le=0.75)


class MatchRadarSummary(BaseModel):
    """Real-time lobby Broadcast Drama, Upset Watch, Late-Goal Threat, and Tactical Pressure Radar."""

    upset_score: float = Field(default=0.0, ge=0.0, le=100.0)
    late_goal_tension_10m: float = Field(default=0.0, ge=0.0, le=1.0)
    tactical_surge_mult: float = Field(default=1.0, ge=0.5, le=2.0)
    tactical_surge_team: str = ""
    tags: list[str] = Field(default_factory=list)


class RemainingXG(BaseModel):
    """Expected remaining goals Lambda_H(t), Lambda_A(t) from minute t to full time."""

    home: float = Field(..., ge=0.0)
    away: float = Field(..., ge=0.0)


class MatchProbabilities(BaseModel):
    """Three-way match outcome probabilities derived from the 11x11 score matrix."""

    home_win: float
    draw: float
    away_win: float


class ExactScoreProbability(BaseModel):
    """Exact final scoreline cell entry from the 11x11 score matrix."""

    score: str
    home_goals: int = Field(..., ge=0, le=10)
    away_goals: int = Field(..., ge=0, le=10)
    probability: float = Field(..., ge=0.0, le=1.0)


class TrajectoryQueryResult(BaseModel):
    """Canonical output of TrajectoryEngine.query(minute, ...)."""

    minute: float
    added_time: int = 0
    phi_time: float = Field(..., ge=0.0, le=1.5)
    bayesian_multiplier_home: float = Field(default=1.0, ge=0.5, le=2.0)
    bayesian_multiplier_away: float = Field(default=1.0, ge=0.5, le=2.0)
    state: MatchStateSnapshot
    remaining_xg: RemainingXG
    probabilities: MatchProbabilities
    score_matrix_11x11: list[list[float]]
    top_exact_scores: list[ExactScoreProbability]


class RibbonPoint(BaseModel):
    """Single time-series point on the Live Probability Ribbon (0' -> 90'+)."""

    minute: float
    label: str
    home_win: float
    draw: float
    away_win: float
    home_goals: int
    away_goals: int
    home_reds: int
    away_reds: int
    event_id: str | None = None
    is_post_event: bool = False


class EventTimelineMarker(BaseModel):
    """Rich popover metadata for a Goal or Red Card marker on the Ribbon chart."""

    event: MatchEvent
    score_after: str
    prob_before: MatchProbabilities
    prob_after: MatchProbabilities
    home_win_swing: float
    away_win_swing: float
    summary_vi: str
    summary_en: str


class MatchSummary(BaseModel):
    """Match card summary displayed in the Lobby and Match Header."""

    match_id: str
    mode: MatchMode
    league_vi: str
    league_en: str
    home_team: str
    away_team: str
    home_short: str
    away_short: str
    home_color: str = "#10B981"
    away_color: str = "#F97316"
    lambda_home_pre: float = Field(..., gt=0.05, le=6.0)
    lambda_away_pre: float = Field(..., gt=0.05, le=6.0)
    current_minute: float = Field(default=0.0, ge=0.0, le=130.0)
    total_minutes: int = 90
    added_time: int = 3
    status: MatchStatus = "live"
    playback_speed: float = 1.0
    state: MatchStateSnapshot
    probabilities: MatchProbabilities
    headline_vi: str = ""
    headline_en: str = ""
    live_stats: LiveTacticalStats = Field(default_factory=LiveTacticalStats)
    knockout: KnockoutConfig = Field(default_factory=KnockoutConfig)
    radar: MatchRadarSummary = Field(default_factory=MatchRadarSummary)


class MatchFullStateResponse(BaseModel):
    """Full initial payload for the Match Dashboard."""

    match: MatchSummary
    events: list[MatchEvent]
    markers: list[EventTimelineMarker]
    ribbon: list[RibbonPoint]
    current_query: TrajectoryQueryResult


class CustomMatchCreateRequest(BaseModel):
    """Payload to create a custom real-world match from pre-match xG or Attack/Defense team ratings."""

    home_team: str = Field(..., min_length=2, max_length=60)
    away_team: str = Field(..., min_length=2, max_length=60)
    league_vi: str = "Trận Đấu Tự Tạo"
    league_en: str = "Custom Match Tracker"
    lambda_home_pre: float | None = Field(default=None, gt=0.05, le=6.0)
    lambda_away_pre: float | None = Field(default=None, gt=0.05, le=6.0)
    home_attack: int | None = Field(default=None, ge=1, le=100)
    home_defense: int | None = Field(default=None, ge=1, le=100)
    away_attack: int | None = Field(default=None, ge=1, le=100)
    away_defense: int | None = Field(default=None, ge=1, le=100)
    initial_minute: float = Field(default=0.0, ge=0.0, le=120.0)
    home_goals: int = Field(default=0, ge=0, le=15)
    away_goals: int = Field(default=0, ge=0, le=15)
    home_reds: int = Field(default=0, ge=0, le=4)
    away_reds: int = Field(default=0, ge=0, le=4)
    added_time: int = Field(default=4, ge=0, le=20)
    auto_tick: bool = False
    knockout: KnockoutConfig | None = None


class MatchEventCreateRequest(BaseModel):
    """Payload to inject a live Goal or Red Card into a match."""

    minute: float | None = Field(default=None, ge=0.0, le=125.0)
    type: EventType
    team: TeamSide
    player: str = ""


class MatchControlRequest(BaseModel):
    """Playback and clock control request for replay and custom matches."""

    action: Literal["play", "pause", "reset", "seek", "speed"]
    minute: float | None = Field(default=None, ge=0.0, le=125.0)
    speed: float | None = Field(default=None, ge=0.25, le=30.0)


class TeamStrengthConvertRequest(BaseModel):
    """Pure football Attack & Defense ratings (1–100) converted into pre-match expected goals."""

    home_attack: int = Field(default=80, ge=1, le=100)
    home_defense: int = Field(default=78, ge=1, le=100)
    away_attack: int = Field(default=76, ge=1, le=100)
    away_defense: int = Field(default=75, ge=1, le=100)
    home_advantage: float = Field(default=1.12, ge=1.0, le=1.35)


class TeamStrengthConvertResponse(BaseModel):
    """Pre-match expected goals (lambda_H, lambda_A) and kickoff match outlook from team ratings."""

    lambda_home_pre: float
    lambda_away_pre: float
    kickoff_probabilities: MatchProbabilities
    rating_summary_vi: str
    rating_summary_en: str

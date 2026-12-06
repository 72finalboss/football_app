"""Pydantic v2 schemas for Coach's Tactical Lab, Broadcast Caster Desk, Shot-Map, Zone Diagnostics, WPA, Knockout & Alerts."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.match_schema import (
    KnockoutConfig,
    LiveTacticalStats,
    MatchProbabilities,
    ShotOutcome,
    TeamSide,
)


class ShotEvent(BaseModel):
    """Single pitch shot event with normalized (x, y) pitch coordinates and xG value."""

    id: str
    minute: float = Field(..., ge=0.0, le=130.0)
    team: TeamSide
    player: str
    x: float = Field(..., ge=0.0, le=100.0)  # 0..100 pitch length (Home attacks -> 100, Away -> 0)
    y: float = Field(..., ge=0.0, le=100.0)  # 0..100 pitch width
    xg: float = Field(..., ge=0.01, le=0.99)
    outcome: ShotOutcome
    body_part: str = "right_foot"


class MomentumBarPoint(BaseModel):
    """Minute-by-minute Attack Momentum bar (>0 Home dominance, <0 Away dominance)."""

    minute: int
    pressure: float = Field(..., ge=-100.0, le=100.0)


class PlayerWPAEntry(BaseModel):
    """Player Win-Probability Added (WPA) leaderboard entry."""

    player: str
    team: TeamSide
    goals: int = 0
    red_cards: int = 0
    shots: int = 0
    xg: float = 0.0
    total_wpa: float  # Positive favors player's own team
    peak_moment_minute: float | None = None
    peak_moment_vi: str = ""
    peak_moment_en: str = ""


class KnockoutQualificationResult(BaseModel):
    """Qualification probabilities across 90', Extra Time (30'), and Penalty Shootout."""

    enabled: bool = False
    is_two_leg: bool = False
    aggregate_home: int = 0
    aggregate_away: int = 0
    first_leg_home_goals: int = 0
    first_leg_away_goals: int = 0
    home_qualify_prob: float = 0.5
    away_qualify_prob: float = 0.5
    extra_time_prob: float = 0.0
    penalties_prob: float = 0.0
    home_qualify_90: float = 0.0
    away_qualify_90: float = 0.0
    home_qualify_et: float = 0.0
    away_qualify_et: float = 0.0
    home_qualify_pens: float = 0.0
    away_qualify_pens: float = 0.0


class BayesianAdjustmentSummary(BaseModel):
    """Prior vs posterior team scoring rates from live in-play Bayesian updating."""

    lambda_home_prior: float
    lambda_away_prior: float
    lambda_home_posterior: float
    lambda_away_posterior: float
    multiplier_home: float
    multiplier_away: float
    live_weight: float
    signal_summary_vi: str
    signal_summary_en: str


class GoalThreatOutlook(BaseModel):
    """Pure football immediate goal imminence & conceding risk for coaches and casters."""

    next_5m: float
    next_10m: float
    next_15m: float
    home_concede_10m: float
    away_concede_10m: float
    next_goal_home: float
    next_goal_away: float
    no_more_goals: float
    home_clean_sheet: float
    away_clean_sheet: float


PitchZoneKey = Literal["central_box", "left_channel", "right_channel", "long_range"]


class PitchZoneMetric(BaseModel):
    """Shot volume and xG concentration within one tactical pitch zone."""

    zone: PitchZoneKey
    label_vi: str
    label_en: str
    home_shots: int = 0
    away_shots: int = 0
    home_xg: float = 0.0
    away_xg: float = 0.0
    home_share_pct: float = 0.0
    away_share_pct: float = 0.0


class TeamFinishingDiagnostic(BaseModel):
    """Finishing clinicality (Goals - xG) and shot-quality metrics for a team."""

    team: TeamSide
    goals: int
    xg: float
    finishing_delta: float  # goals - xg (>0 clinical, <0 wasteful)
    shots: int
    sot: int
    big_chances: int
    xg_per_shot: float
    primary_zone_vi: str
    primary_zone_en: str
    verdict_vi: str
    verdict_en: str


class MatchAnalyticsResponse(BaseModel):
    """Complete tactical analytics payload: Momentum, Shot-Map, Pitch Zones, Finishing, Bayesian, WPA & Knockout."""

    match_id: str
    minute: float
    live_stats: LiveTacticalStats
    bayesian: BayesianAdjustmentSummary
    goal_threat: GoalThreatOutlook
    momentum_wave: list[MomentumBarPoint]
    shots: list[ShotEvent]
    pitch_zones: list[PitchZoneMetric]
    home_finishing: TeamFinishingDiagnostic
    away_finishing: TeamFinishingDiagnostic
    wpa_leaderboard: list[PlayerWPAEntry]
    mvp: PlayerWPAEntry | None = None
    knockout: KnockoutQualificationResult


PostureKey = Literal["low_block", "balanced", "high_press", "all_out_attack"]


class TacticalPostureOption(BaseModel):
    """Evaluated tactical posture showing exact Win%, Clean Sheet%, Conceding Risk & Qualify% tradeoffs."""

    posture: PostureKey
    label_vi: str
    label_en: str
    formation_hint: str
    attack_mult: float
    defense_mult: float
    win_prob: float
    draw_prob: float
    loss_prob: float
    win_delta: float
    not_lose_delta: float
    clean_sheet_prob: float
    concede_10m_prob: float
    qualify_prob: float | None = None
    qualify_delta: float | None = None
    is_recommended: bool = False
    rationale_vi: str
    rationale_en: str


class SubstitutionImpactOption(BaseModel):
    """Simulated impact of a sideline bench substitution archetype."""

    sub_key: str
    label_vi: str
    label_en: str
    role_tag: str
    attack_delta_pct: int
    defense_delta_pct: int
    win_prob: float
    win_delta: float
    concede_10m_delta: float
    qualify_delta: float | None = None
    summary_vi: str
    summary_en: str


class PivotMinutePoint(BaseModel):
    """Projected win/qualify advantage of Low Block vs Balanced vs High Press at future match minutes."""

    minute: int
    low_block_win: float
    balanced_win: float
    high_press_win: float
    optimal_posture: PostureKey


class CoachDecisionLabResponse(BaseModel):
    """Coach's Sideline War Room: Posture Optimizer, Bench Sub Simulator & Optimal Pivot-Minute Curve."""

    match_id: str
    minute: float
    focus_side: TeamSide
    focus_team: str
    opponent_team: str
    baseline_win_prob: float
    baseline_draw_prob: float
    baseline_loss_prob: float
    baseline_qualify_prob: float | None = None
    recommended_posture: PostureKey
    headline_call_vi: str
    headline_call_en: str
    optimal_lockdown_minute: int | None = None
    postures: list[TacticalPostureOption]
    substitutions: list[SubstitutionImpactOption]
    pivot_curve: list[PivotMinutePoint]


class NextGoalSwingPreview(BaseModel):
    """Instant broadcast preview of Win% and Qualify% swings if either team scores next right now."""

    baseline: MatchProbabilities
    if_home_scores: MatchProbabilities
    if_away_scores: MatchProbabilities
    home_goal_swing_pct: float
    away_goal_swing_pct: float
    home_qualify_if_home_scores: float | None = None
    home_qualify_if_away_scores: float | None = None
    summary_vi: str
    summary_en: str


TalkingPointCategory = Literal[
    "breaking",
    "next_goal",
    "finishing",
    "momentum",
    "knockout",
    "coach_call",
    "mvp",
]


class CasterTalkingPoint(BaseModel):
    """Ready-to-read live broadcast talking point / on-air stat nugget (VI & EN)."""

    id: str
    category: TalkingPointCategory
    priority: int = Field(default=1, ge=1, le=5)
    badge_vi: str
    badge_en: str
    headline_vi: str
    headline_en: str
    script_vi: str
    script_en: str
    metric_highlight: str = ""


class BroadcastCasterDeskResponse(BaseModel):
    """Live Broadcast & Commentary Desk payload + Halftime/Live Tactical Briefing."""

    match_id: str
    minute: float
    home_team: str
    away_team: str
    home_short: str
    away_short: str
    score_text: str
    next_goal_swing: NextGoalSwingPreview
    talking_points: list[CasterTalkingPoint]
    briefing_markdown_vi: str
    briefing_markdown_en: str


AlertMetric = Literal[
    "home_win_prob",
    "draw_prob",
    "away_win_prob",
    "goal_next_10m",
    "home_concede_10m",
    "away_concede_10m",
    "extra_time_prob",
]


class AlertRuleCreateRequest(BaseModel):
    """Create a custom Coach/Caster live tactical threshold alert rule."""

    match_id: str
    metric: AlertMetric
    operator: Literal["lt", "gt"]
    threshold: float = Field(..., ge=0.01, le=0.99)
    note: str = ""


class AlertRuleResponse(BaseModel):
    """Persisted Coach/Caster alert rule with live trigger status."""

    id: int
    match_id: str
    metric: AlertMetric
    operator: Literal["lt", "gt"]
    threshold: float
    note: str
    triggered: bool = False
    triggered_minute: float | None = None
    current_value: float | None = None
    created_at: str


class KnockoutUpdateRequest(KnockoutConfig):
    """Request to configure knockout / 2-leg settings on an active match."""

"""Pydantic v2 schemas for matches, exact scoreline predictions, season priors, rosters, and importers."""

from typing import Literal

from pydantic import BaseModel, Field

MatchMode = Literal["live", "replay", "custom", "external"]
EventType = Literal["goal", "red_card"]
TeamSide = Literal["home", "away"]
MatchStatus = Literal["pre_match", "live", "paused", "ft"]
ShotOutcome = Literal["goal", "saved", "blocked", "off_target"]
PlayerPosition = Literal["GK", "DF", "MF", "FW"]


class MatchEvent(BaseModel):
    """Single timeline event (Goal or Red Card) during a match."""

    id: str
    minute: float = Field(..., ge=0.0, le=135.0)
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
    home_shots: int = Field(default=0, ge=0, le=80)
    away_shots: int = Field(default=0, ge=0, le=80)
    home_sot: int = Field(default=0, ge=0, le=50)
    away_sot: int = Field(default=0, ge=0, le=50)
    home_big_chances: int = Field(default=0, ge=0, le=25)
    away_big_chances: int = Field(default=0, ge=0, le=25)
    home_possession: float = Field(default=50.0, ge=5.0, le=95.0)
    away_possession: float = Field(default=50.0, ge=5.0, le=95.0)
    home_dangerous_attacks: int = Field(default=0, ge=0, le=400)
    away_dangerous_attacks: int = Field(default=0, ge=0, le=400)
    home_corners: int = Field(default=0, ge=0, le=40)
    away_corners: int = Field(default=0, ge=0, le=40)
    home_shots_10m: int = Field(default=0, ge=0, le=30)
    away_shots_10m: int = Field(default=0, ge=0, le=30)
    home_xg_5m_decay: float = Field(default=0.0, ge=0.0, le=10.0)
    away_xg_5m_decay: float = Field(default=0.0, ge=0.0, le=10.0)
    home_xg_15m_decay: float = Field(default=0.0, ge=0.0, le=12.0)
    away_xg_15m_decay: float = Field(default=0.0, ge=0.0, le=12.0)
    home_box_shots_15m: int = Field(default=0, ge=0, le=30)
    away_box_shots_15m: int = Field(default=0, ge=0, le=30)
    home_field_tilt_15m: float | None = Field(default=None, ge=0.0, le=1.0)


class KnockoutConfig(BaseModel):
    """Single-leg or 2-leg aggregate knockout settings (Extra Time + Penalties)."""

    enabled: bool = False
    is_two_leg: bool = False
    first_leg_home_goals: int = Field(default=0, ge=0, le=15)
    first_leg_away_goals: int = Field(default=0, ge=0, le=15)
    home_penalty_skill: float = Field(default=0.515, ge=0.20, le=0.80)


class MatchRadarSummary(BaseModel):
    """Real-time lobby Broadcast Drama, Upset Watch, Late-Goal Threat, and Tactical Pressure Radar."""

    upset_score: float = Field(default=0.0, ge=0.0, le=100.0)
    late_goal_tension_10m: float = Field(default=0.0, ge=0.0, le=1.0)
    tactical_surge_mult: float = Field(default=1.0, ge=0.5, le=2.0)
    tactical_surge_team: str = ""
    tags: list[str] = Field(default_factory=list)


class RemainingXG(BaseModel):
    """Expected goals pair (Home, Away) for remaining or projected full-time totals."""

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


class ScorelinePredictionSummary(BaseModel):
    """Explicit Exact Scoreline Prediction summary derived from bivariate Dixon-Coles distribution."""

    most_likely_score: ExactScoreProbability
    top_5_scores: list[ExactScoreProbability]
    projected_final_goals: RemainingXG
    projected_final_xg: RemainingXG
    score_grid_6x6: list[list[float]]  # 6x6 folded grid over 0, 1, 2, 3, 4, 5+ summing to 1.0
    grid_labels: list[str] = Field(default_factory=lambda: ["0", "1", "2", "3", "4", "5+"])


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
    scoreline_prediction: ScorelinePredictionSummary | None = None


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


class PlayerProfile(BaseModel):
    """Real squad player profile with empirical per-90 rates, active pitch state, and shootout skill."""

    player_id: str
    name: str
    team: TeamSide
    jersey: int | None = None
    position: PlayerPosition = "MF"
    is_starter: bool = True
    is_on_pitch: bool = True
    minutes_played: float = Field(default=0.0, ge=0.0, le=140.0)
    fatigue_factor: float = Field(default=1.0, ge=0.5, le=1.1)
    xg_per90: float = Field(default=0.14, ge=0.0, le=3.5)
    xa_per90: float = Field(default=0.10, ge=0.0, le=3.5)
    defensive_impact_per90: float = Field(default=0.05, ge=-0.5, le=0.6)
    penalty_conversion: float = Field(default=0.78, ge=0.25, le=0.98)
    gk_penalty_save_pct: float = Field(default=0.18, ge=0.0, le=0.60)
    source: str = "statsbomb"


class TeamSeasonStatsInput(BaseModel):
    """Empirical team season record (Matches Played, GF, GA or xG/90, xGA/90) for prior calibration."""

    matches_played: int = Field(default=10, ge=1, le=70)
    goals_for: float | None = Field(default=None, ge=0.0, le=250.0)
    goals_against: float | None = Field(default=None, ge=0.0, le=250.0)
    xg_for_per90: float | None = Field(default=None, gt=0.05, le=5.0)
    xga_per90: float | None = Field(default=None, gt=0.05, le=5.0)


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
    current_minute: float = Field(default=0.0, ge=0.0, le=135.0)
    total_minutes: int = 90
    added_time: int = 3
    status: MatchStatus = "live"
    playback_speed: float = 1.0
    state: MatchStateSnapshot
    probabilities: MatchProbabilities
    most_likely_score: ExactScoreProbability | None = None
    projected_final_goals: RemainingXG | None = None
    telemetry_source: str = "statsbomb"
    auto_polling_seconds: int | None = None
    headline_vi: str = ""
    headline_en: str = ""
    live_stats: LiveTacticalStats = Field(default_factory=LiveTacticalStats)
    knockout: KnockoutConfig = Field(default_factory=KnockoutConfig)
    radar: MatchRadarSummary = Field(default_factory=MatchRadarSummary)
    var_rollback_depth: int = Field(default=0, ge=0)
    var_rollback_count: int = Field(default=0, ge=0)
    last_var_notice_vi: str = ""
    last_var_notice_en: str = ""


class MatchFullStateResponse(BaseModel):
    """Full initial payload for the Match Dashboard."""

    match: MatchSummary
    events: list[MatchEvent]
    markers: list[EventTimelineMarker]
    ribbon: list[RibbonPoint]
    current_query: TrajectoryQueryResult


class CustomMatchCreateRequest(BaseModel):
    """Payload to create a custom real-world match from Season Stats, Attack/Defense ratings, or direct xG."""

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
    home_season_stats: TeamSeasonStatsInput | None = None
    away_season_stats: TeamSeasonStatsInput | None = None
    league_avg_goals: float = Field(default=1.36, ge=0.7, le=2.5)
    initial_minute: float = Field(default=0.0, ge=0.0, le=120.0)
    home_goals: int = Field(default=0, ge=0, le=15)
    away_goals: int = Field(default=0, ge=0, le=15)
    home_reds: int = Field(default=0, ge=0, le=4)
    away_reds: int = Field(default=0, ge=0, le=4)
    added_time: int = Field(default=4, ge=0, le=20)
    auto_tick: bool = False
    knockout: KnockoutConfig | None = None
    roster: list[PlayerProfile] | None = None
    roster_csv: str | None = None


class MatchEventCreateRequest(BaseModel):
    """Payload to inject a live Goal or Red Card into a match."""

    minute: float | None = Field(default=None, ge=0.0, le=128.0)
    type: EventType
    team: TeamSide
    player: str = ""


class VarRollbackRequest(BaseModel):
    """Payload to roll back the latest major event (Goal, Red Card, or Shot) after VAR overturn."""

    reason: str = Field(default="VAR Disallowed / Overturned", max_length=120)
    snapshot_id: str | None = None


class MatchControlRequest(BaseModel):
    """Playback and clock control request for replay and custom matches."""

    action: Literal["play", "pause", "reset", "seek", "speed"]
    minute: float | None = Field(default=None, ge=0.0, le=128.0)
    speed: float | None = Field(default=None, ge=0.25, le=30.0)


class TeamStrengthConvertRequest(BaseModel):
    """Convert Attack/Defense ratings (1–100) OR Empirical Season Stats (MP, GF, GA / xG90) into pre-match xG."""

    home_attack: int = Field(default=80, ge=1, le=100)
    home_defense: int = Field(default=78, ge=1, le=100)
    away_attack: int = Field(default=76, ge=1, le=100)
    away_defense: int = Field(default=75, ge=1, le=100)
    home_advantage: float = Field(default=1.10, ge=1.0, le=1.35)
    home_season_stats: TeamSeasonStatsInput | None = None
    away_season_stats: TeamSeasonStatsInput | None = None
    league_avg_goals: float = Field(default=1.36, ge=0.7, le=2.5)


class TeamStrengthConvertResponse(BaseModel):
    """Pre-match expected goals (lambda_H, lambda_A), kickoff 1X2 & exact scoreline preview."""

    lambda_home_pre: float
    lambda_away_pre: float
    kickoff_probabilities: MatchProbabilities
    most_likely_score: ExactScoreProbability | None = None
    top_scores: list[ExactScoreProbability] = Field(default_factory=list)
    rating_summary_vi: str
    rating_summary_en: str


class ExternalSyncRequest(BaseModel):
    """Optional multi-competition & date filter when syncing real fixtures from ESPN."""

    leagues: list[str] | None = None
    date: str | None = Field(default=None, description="Optional YYYYMMDD matchday date")


class ESPNImportRequest(BaseModel):
    """Direct universal ESPN match import via numeric Event ID or full ESPN Match URL."""

    event_id_or_url: str = Field(..., min_length=3, max_length=350)


class StatsBombSeasonEntry(BaseModel):
    """Competition-season entry parsed dynamically from Hudl/StatsBomb Open Data competitions.json."""

    competition_id: int
    season_id: int
    competition_name: str
    season_name: str
    country_name: str = ""
    competition_gender: str = "male"
    label: str
    is_featured: bool = False


class StatsBombCatalogEntry(BaseModel):
    """Entry in the browsable StatsBomb Open Data match catalog."""

    statsbomb_match_id: int
    competition_id: int
    season_id: int
    competition_name: str
    match_date: str
    stage: str = ""
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    is_bundled: bool = False


class StatsBombImportRequest(BaseModel):
    """Import any real StatsBomb Open Data match into the live workspace."""

    statsbomb_match_id: int
    competition_id: int = 55
    season_id: int = 282
    initial_minute: float | None = Field(default=None, ge=0.0, le=120.0)


class TeamPresetEntry(BaseModel):
    """Real Big-5 club season record (MP, GF, GA) aggregated from OpenFootball open datasets."""

    team_id: str
    team_name: str
    league_code: str
    league_name: str
    season: str
    matches_played: int
    goals_for: int
    goals_against: int
    glm_attack: float | None = None
    glm_defense: float | None = None

"""Pydantic v2 schemas for matches, exact scoreline predictions, season priors, rosters, and importers."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, PrivateAttr

from app.engine.competitions import SyncGroup
from app.engine.fitted_params import default_added_time
from app.schemas.base import ApiModel

MatchMode = Literal["live", "replay", "custom", "external"]
EventType = Literal["goal", "red_card"]
TeamSide = Literal["home", "away"]
MatchStatus = Literal["pre_match", "live", "paused", "ft"]
CalledOff = Literal["abandoned", "postponed", "cancelled"]
ShotOutcome = Literal["goal", "saved", "blocked", "off_target"]
PlayerPosition = Literal["GK", "DF", "MF", "FW"]
# where a match's pre-match goal rates came from (club_cup_only: a club from a country without league data, rated
# from its European cup results)
PriorSource = Literal["intl_elo_glm", "club_elo_glm", "club_cup_only", "standings", "season_history", "fallback"]


class MatchEvent(ApiModel):
    """Single timeline event (Goal or Red Card) during a match."""

    id: str
    minute: float = Field(..., ge=0.0, le=135.0)
    added_minute: int = Field(default=0, ge=0, le=30)
    type: EventType
    team: TeamSide
    player: str = ""
    detail_vi: str = ""
    detail_en: str = ""


class MatchStateSnapshot(ApiModel):
    """Observable match state S(t) = (g_H, g_A, r_H, r_A) at minute t."""

    home_goals: int = Field(default=0, ge=0)
    away_goals: int = Field(default=0, ge=0)
    home_reds: int = Field(default=0, ge=0, le=5)
    away_reds: int = Field(default=0, ge=0, le=5)


class LiveTacticalStats(ApiModel):
    """Live in-play match telemetry powering Empirical-Bayes scoring-rate adaptation."""

    home_xg: float = Field(default=0.0, ge=0.0, le=15.0)
    away_xg: float = Field(default=0.0, ge=0.0, le=15.0)
    home_shots: int = Field(default=0, ge=0, le=80)
    away_shots: int = Field(default=0, ge=0, le=80)
    home_sot: int = Field(default=0, ge=0, le=50)
    away_sot: int = Field(default=0, ge=0, le=50)
    home_possession: float = Field(default=50.0, ge=0.0, le=100.0)
    away_possession: float = Field(default=50.0, ge=0.0, le=100.0)
    home_corners: int = Field(default=0, ge=0, le=40)
    away_corners: int = Field(default=0, ge=0, le=40)
    home_shots_10m: int = Field(default=0, ge=0, le=80)
    away_shots_10m: int = Field(default=0, ge=0, le=80)
    home_xg_5m_decay: float = Field(default=0.0, ge=0.0, le=15.0)
    away_xg_5m_decay: float = Field(default=0.0, ge=0.0, le=15.0)
    home_xg_15m_decay: float = Field(default=0.0, ge=0.0, le=15.0)
    away_xg_15m_decay: float = Field(default=0.0, ge=0.0, le=15.0)
    home_box_shots_15m: int = Field(default=0, ge=0, le=80)
    away_box_shots_15m: int = Field(default=0, ge=0, le=80)
    home_field_tilt_15m: float | None = Field(default=None, ge=0.0, le=1.0)


class KnockoutConfig(ApiModel):
    """Single-leg or 2-leg aggregate knockout settings (Extra Time + Penalties)."""

    enabled: bool = False
    is_two_leg: bool = False
    first_leg_home_goals: int = Field(default=0, ge=0, le=15)
    first_leg_away_goals: int = Field(default=0, ge=0, le=15)
    # Probability the home side wins a shoot-out when no squads are known: 0.5 by symmetry unless the user sets it
    home_penalty_skill: float = Field(default=0.5, ge=0.0, le=1.0)


class MatchRadarSummary(ApiModel):
    """Real-time lobby Broadcast Drama, Upset Watch, Late-Goal Threat, and Tactical Pressure Radar."""

    upset_score: float = Field(default=0.0, ge=0.0, le=100.0)
    late_goal_tension_10m: float = Field(default=0.0, ge=0.0, le=1.0)
    tactical_surge_mult: float = Field(default=1.0, ge=0.0)
    tactical_surge_team: str = ""
    tags: list[str] = Field(default_factory=list)


class RemainingXG(ApiModel):
    """Expected goals pair (Home, Away) for remaining or projected full-time totals."""

    home: float = Field(..., ge=0.0)
    away: float = Field(..., ge=0.0)


class MatchProbabilities(ApiModel):
    """Three-way match outcome probabilities derived from the 11x11 score matrix."""

    home_win: float
    draw: float
    away_win: float


class ExactScoreProbability(ApiModel):
    """Exact final scoreline cell entry from the 11x11 score matrix."""

    score: str
    home_goals: int = Field(..., ge=0, le=10)
    away_goals: int = Field(..., ge=0, le=10)
    probability: float = Field(..., ge=0.0, le=1.0)


class ScorelinePredictionSummary(ApiModel):
    """Explicit Exact Scoreline Prediction summary derived from bivariate Dixon-Coles distribution."""

    most_likely_score: ExactScoreProbability
    top_5_scores: list[ExactScoreProbability]
    projected_final_goals: RemainingXG
    projected_final_xg: RemainingXG
    score_grid_6x6: list[list[float]]  # 6x6 folded grid over 0, 1, 2, 3, 4, 5+ summing to 1.0
    grid_labels: list[str] = Field(default_factory=lambda: ["0", "1", "2", "3", "4", "5+"])


class TrajectoryQueryResult(ApiModel):
    """Canonical output of TrajectoryEngine.query(minute, ...)."""

    minute: float
    added_time: int = 0
    # Match length the trajectory runs to: 120 once the match has gone to extra time, so the score matrix then
    # covers extra time and the knockout engine must not add another 30 minutes
    total_minutes: int = 90
    phi_time: float = Field(..., ge=0.0, le=1.5)
    bayesian_multiplier_home: float = Field(default=1.0, ge=0.0)
    bayesian_multiplier_away: float = Field(default=1.0, ge=0.0)
    state: MatchStateSnapshot
    remaining_xg: RemainingXG
    probabilities: MatchProbabilities
    score_matrix_11x11: list[list[float]]
    top_exact_scores: list[ExactScoreProbability]
    scoreline_prediction: ScorelinePredictionSummary | None = None
    # the engine's unrounded remaining rates (`remaining_xg` is rounded for display); not part of the response
    _exact_remaining_xg: tuple[float, float] | None = PrivateAttr(default=None)

    @property
    def exact_remaining_xg(self) -> tuple[float, float]:
        """(home, away) remaining expected goals as the engine computed them, so a recomputation from this result
        (Coach Lab baseline, swaps) reproduces its probabilities; the rounded values for a result read from JSON."""
        if self._exact_remaining_xg is not None:
            return self._exact_remaining_xg
        return self.remaining_xg.home, self.remaining_xg.away


class RibbonPoint(ApiModel):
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


class EventTimelineMarker(ApiModel):
    """Rich popover metadata for a Goal or Red Card marker on the Ribbon chart."""

    event: MatchEvent
    score_after: str
    prob_before: MatchProbabilities
    prob_after: MatchProbabilities
    home_win_swing: float
    away_win_swing: float
    summary_vi: str
    summary_en: str


class PlayerProfile(ApiModel):
    """Real squad player profile with empirical per-90 rates, active pitch state, and shootout skill."""

    player_id: str
    name: str
    team: TeamSide
    jersey: int | None = None
    position: PlayerPosition = "MF"
    # false: the source does not say where this player plays (most unused substitutes), `position` is a stand-in
    position_known: bool = True
    is_starter: bool = True
    is_on_pitch: bool = True
    minutes_played: float = Field(default=0.0, ge=0.0, le=140.0)
    fatigue_factor: float = Field(default=1.0, ge=0.0, le=1.0)
    # per-90 rates and penalty numbers come from the feed / StatsBomb history or the calibrated position baselines
    # (app.engine.player_profiles); the bounds are only validity ranges
    xg_per90: float = Field(ge=0.0, le=3.5)
    xa_per90: float = Field(ge=0.0, le=3.5)
    penalty_conversion: float = Field(ge=0.0, le=1.0)
    gk_penalty_save_pct: float = Field(ge=0.0, le=1.0)
    source: str = "statsbomb"


class TeamSeasonStatsInput(ApiModel):
    """A team's season record so far (matches played, goals for, goals against)."""

    matches_played: int = Field(ge=0, le=70)
    goals_for: float | None = Field(default=None, ge=0.0, le=250.0)
    goals_against: float | None = Field(default=None, ge=0.0, le=250.0)


class PreMatchPriorInfo(ApiModel):
    """Where a match's pre-match goal rates came from and how recent that data is."""

    source: PriorSource
    # the latest result before kick-off in the ratings data the prior used (None: the source has no dated results)
    results_through: date | None = None
    # European cup fixtures: the latest cup result before kick-off (cup data is published later than league data)
    cup_results_through: date | None = None


class MatchSummary(ApiModel):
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
    # a feed match that is not played (on) as listed: "pre_match", or "paused" when it was abandoned while it was followed
    called_off: CalledOff | None = None
    playback_speed: float = 1.0
    state: MatchStateSnapshot
    probabilities: MatchProbabilities
    most_likely_score: ExactScoreProbability | None = None
    projected_final_goals: RemainingXG | None = None
    telemetry_source: str = "statsbomb"
    auto_polling_seconds: int | None = None
    # live feed matches: seconds since the feed last answered, once that is longer than three polls (None: fresh)
    feed_stale_seconds: int | None = None
    # what the feed does not give, or what is going on (score & clock only, estimated minute, suspended, shoot-out,
    # not updated): None when there is nothing to say
    feed_note_vi: str | None = None
    feed_note_en: str | None = None
    headline_vi: str = ""
    headline_en: str = ""
    live_stats: LiveTacticalStats = Field(default_factory=LiveTacticalStats)
    knockout: KnockoutConfig = Field(default_factory=KnockoutConfig)
    radar: MatchRadarSummary = Field(default_factory=MatchRadarSummary)
    var_rollback_depth: int = Field(default=0, ge=0)
    var_rollback_count: int = Field(default=0, ge=0)
    last_var_notice_vi: str = ""
    last_var_notice_en: str = ""
    prior: PreMatchPriorInfo | None = None  # None: rates set by hand (custom matches) or a bundled replay
    kickoff: datetime | None = None  # feed matches only (None too when the feed did not say)


class MatchFullStateResponse(ApiModel):
    """Full initial payload for the Match Dashboard."""

    match: MatchSummary
    events: list[MatchEvent]
    markers: list[EventTimelineMarker]
    ribbon: list[RibbonPoint]
    current_query: TrajectoryQueryResult


class CustomMatchCreateRequest(ApiModel):
    """Payload to create a custom match from season records or directly entered pre-match expected goals."""

    home_team: str = Field(..., min_length=2, max_length=60)
    away_team: str = Field(..., min_length=2, max_length=60)
    league_vi: str = "Trận Đấu Tự Tạo"
    league_en: str = "Custom Match Tracker"
    lambda_home_pre: float | None = Field(default=None, gt=0.05, le=6.0)
    lambda_away_pre: float | None = Field(default=None, gt=0.05, le=6.0)
    home_season_stats: TeamSeasonStatsInput | None = None
    away_season_stats: TeamSeasonStatsInput | None = None
    initial_minute: float = Field(default=0.0, ge=0.0, le=120.0)
    home_goals: int = Field(default=0, ge=0, le=15)
    away_goals: int = Field(default=0, ge=0, le=15)
    home_reds: int = Field(default=0, ge=0, le=4)
    away_reds: int = Field(default=0, ge=0, le=4)
    added_time: int = Field(default_factory=default_added_time, ge=0, le=20)
    auto_tick: bool = False
    knockout: KnockoutConfig | None = None
    roster: list[PlayerProfile] | None = None
    roster_csv: str | None = None


class MatchEventCreateRequest(ApiModel):
    """Payload to inject a live Goal or Red Card into a match."""

    minute: float | None = Field(default=None, ge=0.0, le=128.0)
    type: EventType
    team: TeamSide
    player: str = ""


class VarRollbackRequest(ApiModel):
    """Payload to roll back the latest major event (Goal, Red Card, or Shot) after VAR overturn."""

    reason: str = Field(default="VAR Disallowed / Overturned", max_length=120)
    snapshot_id: str | None = None


class MatchControlRequest(ApiModel):
    """Playback and clock control request for replay and custom matches."""

    action: Literal["play", "pause", "reset", "seek", "speed"]
    minute: float | None = Field(default=None, ge=0.0, le=128.0)
    speed: float | None = Field(default=None, ge=0.25, le=30.0)


class TeamStrengthConvertRequest(ApiModel):
    """Convert two season records (MP, GF, GA) into pre-match expected goals."""

    home_season_stats: TeamSeasonStatsInput
    away_season_stats: TeamSeasonStatsInput


class TeamStrengthConvertResponse(ApiModel):
    """Pre-match expected goals (lambda_H, lambda_A), kickoff 1X2 & exact scoreline preview."""

    lambda_home_pre: float
    lambda_away_pre: float
    kickoff_probabilities: MatchProbabilities
    most_likely_score: ExactScoreProbability | None = None
    top_scores: list[ExactScoreProbability] = Field(default_factory=list)
    rating_summary_vi: str
    rating_summary_en: str


class ExternalSyncRequest(ApiModel):
    """Optional multi-competition & date filter when syncing real fixtures from ESPN."""

    leagues: list[str] | None = None
    date: str | None = Field(default=None, description="Optional YYYYMMDD matchday date")


class LiveFeedProviderStatus(ApiModel):
    name: str
    configured: bool
    last_checked: datetime | None = None
    last_ok: datetime | None = None
    last_error: str | None = None
    last_fixture_count: int = 0


class LiveFeedStatus(ApiModel):
    """Whether any live-score provider works right now, and what to do if none does."""

    live_available: bool
    providers: list[LiveFeedProviderStatus]
    last_sync_at: datetime | None = None
    live_matches: int = 0
    hint_en: str | None = None
    hint_vi: str | None = None
    # the live poller: how long its last pass took, how many passes it made, and how many took longer than its
    # interval (so the next one started late)
    last_poll_seconds: float | None = None
    polls: int = 0
    late_polls: int = 0


class SyncCompetition(ApiModel):
    """One competition the ESPN sync can follow, from the backend's competition table."""

    slug: str
    name_vi: str
    name_en: str
    group: SyncGroup
    default_selected: bool


class ESPNImportRequest(ApiModel):
    """Direct universal ESPN match import via numeric Event ID or full ESPN Match URL."""

    event_id_or_url: str = Field(..., min_length=3, max_length=350)


class StatsBombSeasonEntry(ApiModel):
    """Competition-season entry parsed dynamically from Hudl/StatsBomb Open Data competitions.json."""

    competition_id: int
    season_id: int
    competition_name: str
    season_name: str
    country_name: str = ""
    competition_gender: str = "male"
    label: str
    is_featured: bool = False


class StatsBombCatalogEntry(ApiModel):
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


class StatsBombImportRequest(ApiModel):
    """Import any real StatsBomb Open Data match into the live workspace."""

    statsbomb_match_id: int
    competition_id: int = 55
    season_id: int = 282
    initial_minute: float | None = Field(default=None, ge=0.0, le=120.0)


class TeamPresetEntry(ApiModel):
    """Real Big-5 club season record (MP, GF, GA) aggregated from OpenFootball open datasets."""

    team_id: str
    team_name: str
    league_code: str
    league_name: str
    season: str
    matches_played: int
    goals_for: int
    goals_against: int

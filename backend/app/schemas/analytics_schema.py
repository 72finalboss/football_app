"""Pydantic v2 schemas for Coach's Tactical Lab, Real Roster Swaps, Geometric Shot Logger, 5-Taker Shootout & Calibration."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.base import ApiModel
from app.schemas.match_schema import (
    KnockoutConfig,
    LiveTacticalStats,
    MatchEvent,
    MatchProbabilities,
    MatchStateSnapshot,
    MatchSummary,
    PlayerProfile,
    ShotOutcome,
    TeamSide,
)


class ShotEvent(ApiModel):
    """Single pitch shot event with normalized (x, y) pitch coordinates, xG, geometry, and counterfactual WPA."""

    id: str
    minute: float = Field(..., ge=0.0, le=135.0)
    team: TeamSide
    player: str
    x: float = Field(..., ge=0.0, le=100.0)  # 0..100 pitch length (Home attacks -> 100, Away -> 0)
    y: float = Field(..., ge=0.0, le=100.0)  # 0..100 pitch width
    xg: float = Field(..., ge=0.0, le=1.0)  # a scoring probability
    outcome: ShotOutcome
    body_part: str = "right_foot"
    distance_m: float | None = None
    goal_angle_deg: float | None = None
    is_header: bool = False
    is_set_piece: bool = False
    is_penalty: bool = False
    under_pressure: bool = False
    wpa_swing: float = 0.0
    xg_source: str = "statsbomb"


class ShotLogCreateRequest(ApiModel):
    """Tap-on-Pitch Geometric Logistic Shot Logger request."""

    minute: float | None = Field(default=None, ge=0.0, le=128.0)
    team: TeamSide
    player: str = ""
    x: float = Field(..., ge=0.0, le=100.0)
    y: float = Field(..., ge=0.0, le=100.0)
    outcome: ShotOutcome = "saved"
    is_header: bool = False
    is_set_piece: bool = False
    is_penalty: bool = False
    under_pressure: bool = False


class MomentumBarPoint(ApiModel):
    """Minute-by-minute Event-Driven Attack Momentum bar (>0 Home dominance, <0 Away dominance)."""

    minute: int
    pressure: float = Field(..., ge=-100.0, le=100.0)


class PlayerWPAEntry(ApiModel):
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


class PenaltyTakerEntry(ApiModel):
    """Individual penalty shootout taker in the 5-kick Markov lineup."""

    order: int
    player: str
    position: str = "FW"
    base_conversion: float
    effective_conversion: float


class PenaltyShootoutDetail(ApiModel):
    """Exact 5-Taker + GK Save% + Sudden-Death Markov Penalty Shootout breakdown."""

    home_shootout_win_prob: float
    away_shootout_win_prob: float
    sudden_death_prob: float
    home_gk_name: str = ""
    away_gk_name: str = ""
    home_gk_save_pct: float = 0.18
    away_gk_save_pct: float = 0.18
    home_takers: list[PenaltyTakerEntry] = Field(default_factory=list)
    away_takers: list[PenaltyTakerEntry] = Field(default_factory=list)
    source: str = "markov_5taker"


class KnockoutQualificationResult(ApiModel):
    """Qualification probabilities across 90', Extra Time (30'), and 5-Taker Penalty Shootout."""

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
    shootout_detail: PenaltyShootoutDetail | None = None


class BayesianAdjustmentSummary(ApiModel):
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


class GoalThreatOutlook(ApiModel):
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


class PitchZoneMetric(ApiModel):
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


class TeamFinishingDiagnostic(ApiModel):
    """Finishing clinicality (Goals - xG) and shot-quality metrics for a team."""

    team: TeamSide
    goals: int
    xg: float
    finishing_delta: float  # goals - xg (>0 clinical, <0 wasteful)
    shots: int
    sot: int
    xg_per_shot: float
    primary_zone_vi: str
    primary_zone_en: str
    verdict_vi: str
    verdict_en: str


class MatchAnalyticsResponse(ApiModel):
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
    roster: list[PlayerProfile] = Field(default_factory=list)


class SubstitutionImpactOption(ApiModel):
    """Evaluated substitution impact card (backed by real Starter Out -> Sub In roster swaps)."""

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


class PlayerSwapRecommendation(ApiModel):
    """Real player-for-player substitution recommendation using per-90 rates + fatigue decay."""

    swap_id: str
    starter_out: PlayerProfile
    sub_in: PlayerProfile
    starter_fatigue_pct: float
    attack_mult: float
    defense_mult: float
    attack_delta_pct: float
    defense_delta_pct: float
    win_prob: float
    win_delta: float
    concede_10m_delta: float
    qualify_delta: float | None = None
    projected_goals_delta: float = 0.0
    rationale_vi: str
    rationale_en: str


class SwapSimulateRequest(ApiModel):
    """Simulate (and optionally commit) a specific Starter Out -> Bench Player In swap."""

    side: TeamSide = "home"
    player_out_id: str
    player_in_id: str
    apply_to_match: bool = False


class RosterUpdateRequest(ApiModel):
    """Update squad player profiles via structured JSON or CSV roster lines."""

    roster: list[PlayerProfile] | None = None
    csv_text: str | None = None


class CoachDecisionLabResponse(ApiModel):
    """Coach's Sideline War Room: Real Starter->Sub Swaps from the feed's line-up, with the coach call they imply."""

    match_id: str
    minute: float
    focus_side: TeamSide
    focus_team: str
    opponent_team: str
    baseline_win_prob: float
    baseline_draw_prob: float
    baseline_loss_prob: float
    baseline_qualify_prob: float | None = None
    headline_call_vi: str
    headline_call_en: str
    substitutions: list[SubstitutionImpactOption]
    player_swaps: list[PlayerSwapRecommendation] = Field(default_factory=list)
    on_pitch_roster: list[PlayerProfile] = Field(default_factory=list)
    bench_roster: list[PlayerProfile] = Field(default_factory=list)


class NextGoalSwingPreview(ApiModel):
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
    "scoreline",
    "breaking",
    "next_goal",
    "finishing",
    "momentum",
    "knockout",
    "coach_call",
    "mvp",
]


class CasterTalkingPoint(ApiModel):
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


class BroadcastCasterDeskResponse(ApiModel):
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


class AlertRuleCreateRequest(ApiModel):
    """Create a custom Coach/Caster live tactical threshold alert rule."""

    match_id: str
    metric: AlertMetric
    operator: Literal["lt", "gt"]
    threshold: float = Field(..., gt=0.0, lt=1.0)  # a probability strictly inside (0, 1) can fire
    note: str = ""


class AlertRuleResponse(ApiModel):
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


class CalibrationReliabilityBin(ApiModel):
    """Single probability decile bin in the out-of-sample reliability diagram."""

    bin_label: str
    predicted_mean: float
    observed_freq: float
    count: int


class CheckpointAccuracyItem(ApiModel):
    """Exact scoreline & Brier accuracy at a specific match-minute checkpoint (0', 15', ..., 75')."""

    minute: int
    top1_exact_pct: float
    top3_exact_pct: float
    goal_mae: float
    brier: float


class DatasetSummary(ApiModel):
    """What the calibration was fitted on."""

    source: str
    competitions: list[str]
    total_matches: int
    train_matches: int
    test_matches: int
    total_shots_fitted: int
    total_pitch_events: int
    international_results_matches: int


class ModelCalibrationReport(ApiModel):
    """The fitted parameters and the holdout validation report (the 138-match holdout has been reused to compare
    versions since v3, so its metrics are indicative; the prospective scorecard is the clean test)."""

    schema_version: str
    dataset_summary: DatasetSummary
    dixon_coles_rho: float
    bayesian_prior_kappa: float
    extra_time_intensity_factor: float
    time_intensity_15min_shares: list[float]
    shot_xg_brier: float
    shot_xg_roc_auc: float
    shot_xg_pr_auc: float
    shot_xg_f1_max: float
    penalty_conversion_rate: float
    multiclass_brier: float
    multiclass_log_loss: float
    rps_overall: float
    rps_inplay: float
    macro_f1_overall: float
    weighted_f1_overall: float
    macro_roc_auc_overall: float
    macro_f1_inplay: float
    macro_roc_auc_inplay: float
    calibration_ece: float
    exact_score_top1_prematch_pct: float
    exact_score_top3_prematch_pct: float
    goal_mae_prematch: float
    exact_score_top1_inplay_pct: float
    exact_score_top3_inplay_pct: float
    goal_mae_inplay: float
    checkpoint_accuracy: list[CheckpointAccuracyItem] = Field(default_factory=list)
    reliability_bins: list[CalibrationReliabilityBin] = Field(default_factory=list)


class ProspectiveMetrics(ApiModel):
    """1X2 accuracy of pre-match predictions logged before kick-off, against the 90' result."""

    n_matches: int
    brier: float
    log_loss: float
    rps: float
    baseline_brier: float  # the league-average probabilities logged with each prediction
    baseline_log_loss: float
    brier_gain_vs_baseline: float  # baseline Brier - model Brier (positive = the model is better)
    brier_gain_se: float | None = None  # None below two matches


class ProspectiveInplayMetrics(ApiModel):
    """1X2 accuracy of in-play predictions logged while the match was being played, against the 90' result."""

    n_predictions: int
    n_matches: int
    brier: float
    log_loss: float
    baseline_brier: float  # the same state and clock with league-average pre-match rates, no live statistics
    baseline_log_loss: float
    brier_gain_vs_baseline: float  # baseline Brier - model Brier (positive = the model is better)
    brier_gain_se: float | None = None  # clustered by match; None below two matches


class ProspectiveInplayScorecard(ProspectiveInplayMetrics):
    by_minute: dict[str, ProspectiveInplayMetrics] = Field(default_factory=dict)  # "0-15", ... "75-90", "90+"


class ProspectiveLedgerStatus(ApiModel):
    database_connected: bool
    prediction_rows: int
    inplay_rows: int = 0
    # coverage: matches with an in-play row, and in-play rows per 5-minute bucket ("0-5", ... "85-90", "90+")
    inplay_matches: int = 0
    inplay_rows_by_bucket: dict[str, int] = Field(default_factory=dict)
    inplay_rows_from_poller: int = 0  # added by this process's live poller (the rest: the sweep)
    result_rows: int
    last_sweep_utc: datetime | None = None
    last_sweep_counts: dict[str, int] = Field(default_factory=dict)


class ProspectiveScorecardResponse(ApiModel):
    """Forward-in-time scorecard: overall 0' metrics (absent until a logged prediction has a result), the same per
    prior source, the in-play predictions' metrics by minute, and the ledger's state."""

    n_matches: int
    brier: float | None = None
    log_loss: float | None = None
    rps: float | None = None
    baseline_brier: float | None = None
    baseline_log_loss: float | None = None
    brier_gain_vs_baseline: float | None = None
    brier_gain_se: float | None = None
    by_prior_source: dict[str, ProspectiveMetrics] = Field(default_factory=dict)
    first_kickoff_utc: datetime | None = None
    last_kickoff_utc: datetime | None = None
    model_versions: list[str] = Field(default_factory=list)
    inplay: ProspectiveInplayScorecard | None = None  # in-play predictions of live matches (None until one is scored)
    ledger: ProspectiveLedgerStatus


class Substitution(ApiModel):
    """A substitution made in a match (StatsBomb's line-up changes, or one applied from the coach lab)."""

    minute: float
    team: TeamSide
    player_out: str
    player_in: str


class MinuteCounts(ApiModel):
    """Passes, final-third entries and corners of one whole minute k of a replay (the clock interval (k-1, k])."""

    h_passes: int = 0
    a_passes: int = 0
    h_f3: int = 0
    a_f3: int = 0
    h_cor: int = 0
    a_cor: int = 0


class StatsHistoryPoint(ApiModel):
    """A live feed's running statistics at one poll."""

    minute: float
    stats: LiveTacticalStats


class MatchSeed(ApiModel):
    """Everything a match shows is computed from: the device evaluates, plays and changes its own copy of it.

    `summary` is the match as the server shows it now. The other figures are the match's own (its real length and
    stoppage, its pre-match rates before any applied substitution, its minute unrounded): what is known at a minute is
    computed from them, as the server does.
    """

    summary: MatchSummary
    lambda_home_pre: float
    lambda_away_pre: float
    current_minute: float
    total_minutes: int
    added_time: int
    all_events: list[MatchEvent]
    shots: list[ShotEvent]
    # score / red cards given by a feed (or entered by hand): the state now
    manual_state_override: MatchStateSnapshot | None = None
    # live statistics given by a feed (or entered by hand): the statistics now
    manual_stats_override: LiveTacticalStats | None = None
    minute_telemetry: dict[str, MinuteCounts] = Field(default_factory=dict)
    stats_history: list[StatsHistoryPoint] = Field(default_factory=list)
    roster: list[PlayerProfile] = Field(default_factory=list)
    substitutions: list[Substitution] = Field(default_factory=list)
    shootout_takers: dict[str, list[str]] = Field(default_factory=dict)
    # the side that won the penalty shoot-out, once the match is over (shown only from the final whistle on)
    shootout_winner: TeamSide | None = None
    # scoring-rate multipliers from applied substitutions
    rate_mult_home: float = 1.0
    rate_mult_away: float = 1.0
    # a feed match whose play is over with a shoot-out under way
    shootout: bool = False

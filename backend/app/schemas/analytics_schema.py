"""Pydantic v2 schemas for Derived Markets, +EV/Kelly, Tactical Shot-Map, WPA, Knockout, Portfolio, and Alerts."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.match_schema import (
    KnockoutConfig,
    LiveTacticalStats,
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


class MatchAnalyticsResponse(BaseModel):
    """Complete tactical analytics payload for Tab 1 (Momentum) + Tab 3 (Shot-Map & WPA) + Tab 4 (Knockout)."""

    match_id: str
    minute: float
    live_stats: LiveTacticalStats
    bayesian: BayesianAdjustmentSummary
    momentum_wave: list[MomentumBarPoint]
    shots: list[ShotEvent]
    wpa_leaderboard: list[PlayerWPAEntry]
    mvp: PlayerWPAEntry | None = None
    knockout: KnockoutQualificationResult


class MarketOutcomePrice(BaseModel):
    """Single priced betting/analytical market selection with Fair Odds, +EV%, and Kelly sizing."""

    market_key: str
    group: Literal["main", "totals", "btts_clean", "next_goal", "team_totals", "knockout"]
    label_vi: str
    label_en: str
    probability: float = Field(..., ge=0.0, le=1.0)
    fair_odds: float | None = None
    market_odds: float | None = None
    ev_pct: float | None = None  # Expected Value in % (e.g. +4.2 means +4.2% EV)
    kelly_fraction_pct: float = 0.0  # Recommended % of bankroll (using quarter-Kelly by default)


class AsianHandicapLine(BaseModel):
    """Exact Asian Handicap line (supports whole, half, and quarter-ball split lines)."""

    line: float  # Home handicap (e.g. -0.75, -0.5, 0.0, +0.25)
    label: str
    home_win_prob: float
    push_prob: float
    away_win_prob: float
    home_fair_odds: float | None = None
    away_fair_odds: float | None = None
    home_market_odds: float | None = None
    away_market_odds: float | None = None
    home_ev_pct: float | None = None
    away_ev_pct: float | None = None


class GoalTimingOutlook(BaseModel):
    """Exact analytical probability of a goal arriving in the next 5, 10, or 15 minutes."""

    next_5m: float
    next_10m: float
    next_15m: float
    next_goal_home: float
    next_goal_away: float
    no_more_goals: float


class MatchMarketsResponse(BaseModel):
    """All derived live markets, Fair Odds, Asian Handicaps, Goal Timing, and +EV Edge summary."""

    match_id: str
    minute: float
    main_markets: list[MarketOutcomePrice]
    totals_markets: list[MarketOutcomePrice]
    btts_and_clean_sheet: list[MarketOutcomePrice]
    team_totals: list[MarketOutcomePrice]
    next_goal_markets: list[MarketOutcomePrice]
    asian_handicaps: list[AsianHandicapLine]
    goal_timing: GoalTimingOutlook
    knockout_markets: list[MarketOutcomePrice] = Field(default_factory=list)
    top_edges: list[MarketOutcomePrice] = Field(default_factory=list)


class PaperTradeCreateRequest(BaseModel):
    """Record a virtual paper trade from the Markets & +EV Terminal."""

    match_id: str
    match_label: str
    market_key: str
    selection_label: str
    entry_minute: float = Field(..., ge=0.0, le=130.0)
    model_prob: float = Field(..., ge=0.001, le=0.999)
    user_prob: float | None = Field(default=None, ge=0.001, le=0.999)
    taken_odds: float = Field(..., gt=1.01, le=200.0)
    stake: float = Field(default=25.0, gt=0.0, le=100000.0)


class PaperTradeResponse(BaseModel):
    """Persisted virtual paper trade entry."""

    id: int
    match_id: str
    match_label: str
    market_key: str
    selection_label: str
    entry_minute: float
    model_prob: float
    user_prob: float
    taken_odds: float
    ev_at_entry_pct: float
    stake: float
    status: Literal["open", "won", "lost", "void"]
    pnl: float
    outcome_binary: float | None = None
    created_at: str


class BankrollPoint(BaseModel):
    """Cumulative virtual bankroll curve point."""

    index: int
    label: str
    bankroll: float
    cumulative_pnl: float


class PortfolioSummaryResponse(BaseModel):
    """Aggregate Paper-Trade performance, ROI %, and User vs Model Brier Score calibration."""

    starting_bankroll: float = 1000.0
    current_bankroll: float = 1000.0
    total_pnl: float = 0.0
    roi_pct: float = 0.0
    total_trades: int = 0
    open_trades: int = 0
    won_trades: int = 0
    lost_trades: int = 0
    win_rate_pct: float = 0.0
    model_brier_score: float | None = None
    user_brier_score: float | None = None
    bankroll_curve: list[BankrollPoint] = Field(default_factory=list)
    trades: list[PaperTradeResponse] = Field(default_factory=list)


AlertMetric = Literal[
    "home_win_prob",
    "draw_prob",
    "away_win_prob",
    "goal_next_10m",
    "over_2_5_prob",
    "btts_prob",
]


class AlertRuleCreateRequest(BaseModel):
    """Create a custom live probability or market threshold alert rule."""

    match_id: str
    metric: AlertMetric
    operator: Literal["lt", "gt"]
    threshold: float = Field(..., ge=0.01, le=0.99)
    note: str = ""


class AlertRuleResponse(BaseModel):
    """Persisted alert rule with live trigger status."""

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

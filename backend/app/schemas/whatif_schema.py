"""Pydantic v2 schemas for the Bilingual What-If Simulator Chatbot, Sliders, and Multi-Step Chains."""

from typing import Literal

from pydantic import Field

from app.schemas.base import ApiModel
from app.schemas.match_schema import (
    MatchProbabilities,
    RibbonPoint,
    TeamSide,
    TrajectoryQueryResult,
)

ScenarioIntentType = Literal[
    "equalizer",
    "hold_score",
    "score_change",
    "red_card",
    "compound",
    "inverse_goals",
    "inverse_minute",
    "custom_slider",
]

ChainStepEventType = Literal["home_goal", "away_goal", "home_red", "away_red", "hold"]


class ScenarioSpec(ApiModel):
    """Structured counterfactual parameters parsed from natural language or UI sliders."""

    intent_type: ScenarioIntentType
    target_minute: float = Field(..., ge=0.0, le=125.0)
    baseline_minute: float = Field(..., ge=0.0, le=125.0)
    compare_against_current: bool = False
    target_home_goals: int = Field(..., ge=0, le=15)
    target_away_goals: int = Field(..., ge=0, le=15)
    target_home_reds: int = Field(..., ge=0, le=5)
    target_away_reds: int = Field(..., ge=0, le=5)
    target_team: TeamSide | None = None
    target_win_prob_threshold: float | None = Field(default=None, gt=0.0, lt=1.0)
    parser_source: Literal["rule_engine", "llm_fallback", "slider"] = "rule_engine"
    description_vi: str = ""
    description_en: str = ""


class WhatIfQueryRequest(ApiModel):
    """User request to simulate a counterfactual What-If scenario via NLP or sliders."""

    question: str = Field(default="", max_length=500)
    lang: Literal["vi", "en"] = "vi"
    added_time: int | None = Field(default=None, ge=0, le=25)
    override_minute: float | None = Field(default=None, ge=0.0, le=125.0)
    override_home_goals: int | None = Field(default=None, ge=0, le=15)
    override_away_goals: int | None = Field(default=None, ge=0, le=15)
    override_home_reds: int | None = Field(default=None, ge=0, le=5)
    override_away_reds: int | None = Field(default=None, ge=0, le=5)


class InverseThresholdSolution(ApiModel):
    """Solution for inverse queries (e.g., goals or minute required to reach X% win prob)."""

    achievable: bool
    threshold: float
    team: TeamSide
    required_additional_goals: int | None = None
    required_minute: float | None = None
    achieved_probability: float


class WhatIfSimulationResponse(ApiModel):
    """Complete analytical comparison returned by the What-If Simulator."""

    question: str
    lang: Literal["vi", "en"]
    scenario: ScenarioSpec
    baseline: TrajectoryQueryResult
    counterfactual: TrajectoryQueryResult
    deltas: MatchProbabilities
    delta_matrix_11x11: list[list[float]]
    ghost_ribbon: list[RibbonPoint]
    survival_probability: float | None = None
    inverse_solution: InverseThresholdSolution | None = None
    answer_vi: str
    answer_en: str
    answer: str


class ChainedScenarioStep(ApiModel):
    """Single causal step inside a multi-step What-If chain."""

    minute: float = Field(..., ge=0.0, le=125.0)
    event_type: ChainStepEventType


class ChainedWhatIfRequest(ApiModel):
    """Execute 1-4 sequential counterfactual events to compute a cascading waterfall."""

    steps: list[ChainedScenarioStep] = Field(..., min_length=1, max_length=4)
    lang: Literal["vi", "en"] = "vi"
    added_time: int | None = Field(default=None, ge=0, le=25)


class ChainedStepResult(ApiModel):
    """Waterfall snapshot at one step of a Chained What-If sequence."""

    step_index: int
    minute: float
    event_type: ChainStepEventType
    label_vi: str
    label_en: str
    score_after: str
    reds_after: str
    probabilities_before: MatchProbabilities
    probabilities_after: MatchProbabilities
    step_deltas: MatchProbabilities
    interval_survival_prob: float


class ChainedWhatIfResponse(ApiModel):
    """Complete cascading waterfall, multi-kink Ghost Ribbon, and final 11x11 matrix delta."""

    lang: Literal["vi", "en"]
    baseline: TrajectoryQueryResult
    final_result: TrajectoryQueryResult
    cumulative_deltas: MatchProbabilities
    delta_matrix_11x11: list[list[float]]
    steps: list[ChainedStepResult]
    joint_hold_likelihood: float
    ghost_ribbon: list[RibbonPoint]
    summary_vi: str
    summary_en: str

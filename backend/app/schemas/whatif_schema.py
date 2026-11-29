"""Pydantic v2 schemas for the Bilingual What-If Simulator Chatbot and Scenario Builder."""

from typing import Literal

from pydantic import BaseModel, Field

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


class ScenarioSpec(BaseModel):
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
    target_win_prob_threshold: float | None = Field(default=None, ge=0.01, le=0.999)
    parser_source: Literal["rule_engine", "llm_fallback", "slider"] = "rule_engine"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    description_vi: str = ""
    description_en: str = ""


class WhatIfQueryRequest(BaseModel):
    """User request to simulate a counterfactual What-If scenario via NLP or sliders."""

    question: str = ""
    lang: Literal["vi", "en"] = "vi"
    added_time: int | None = Field(default=None, ge=0, le=25)
    override_minute: float | None = Field(default=None, ge=0.0, le=125.0)
    override_home_goals: int | None = Field(default=None, ge=0, le=15)
    override_away_goals: int | None = Field(default=None, ge=0, le=15)
    override_home_reds: int | None = Field(default=None, ge=0, le=5)
    override_away_reds: int | None = Field(default=None, ge=0, le=5)


class InverseThresholdSolution(BaseModel):
    """Solution for inverse queries (e.g., goals or minute required to reach X% win prob)."""

    achievable: bool
    threshold: float
    team: TeamSide
    required_additional_goals: int | None = None
    required_minute: float | None = None
    achieved_probability: float


class WhatIfSimulationResponse(BaseModel):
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

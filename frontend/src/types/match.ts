// Names for the API types generated from the backend's OpenAPI schema (`api.gen.ts`); edit the Pydantic schemas in
// backend/app/schemas/, then run `python scripts/export_openapi.py` (backend) and `npm run gen:types` (frontend).
import type { components } from "./api.gen";

type Schemas = components["schemas"];

// A model used both in requests and responses gets an `-Input` schema (defaulted fields optional) and an `-Output`
// schema (every field present). These names are the response shapes; a response object is a valid request body too.
export type KnockoutConfig = Schemas["KnockoutConfig-Output"];
export type LiveTacticalStats = Schemas["LiveTacticalStats-Output"];
export type PlayerProfile = Schemas["PlayerProfile-Output"];

export type MatchEvent = Schemas["MatchEvent"];
export type MatchStateSnapshot = Schemas["MatchStateSnapshot"];
export type MatchRadarSummary = Schemas["MatchRadarSummary"];
export type RemainingXG = Schemas["RemainingXG"];
export type MatchProbabilities = Schemas["MatchProbabilities"];
export type ExactScoreProbability = Schemas["ExactScoreProbability"];
export type ScorelinePredictionSummary = Schemas["ScorelinePredictionSummary"];
export type TrajectoryQueryResult = Schemas["TrajectoryQueryResult"];
export type RibbonPoint = Schemas["RibbonPoint"];
export type EventTimelineMarker = Schemas["EventTimelineMarker"];
export type TeamSeasonStatsInput = Schemas["TeamSeasonStatsInput"];
export type LiveFeedProviderStatus = Schemas["LiveFeedProviderStatus"];
export type LiveFeedStatus = Schemas["LiveFeedStatus"];
export type SyncCompetition = Schemas["SyncCompetition"];
export type MatchSummary = Schemas["MatchSummary"];
export type PreMatchPriorInfo = Schemas["PreMatchPriorInfo"];
export type MatchFullStateResponse = Schemas["MatchFullStateResponse"];
export type CustomMatchCreateRequest = Schemas["CustomMatchCreateRequest"];
export type TeamStrengthConvertResponse = Schemas["TeamStrengthConvertResponse"];
export type ExternalSyncRequest = Schemas["ExternalSyncRequest"];
export type StatsBombSeasonEntry = Schemas["StatsBombSeasonEntry"];
export type StatsBombCatalogEntry = Schemas["StatsBombCatalogEntry"];
export type StatsBombImportRequest = Schemas["StatsBombImportRequest"];
export type TeamPresetEntry = Schemas["TeamPresetEntry"];
export type ShotEvent = Schemas["ShotEvent"];
export type ShotLogCreateRequest = Schemas["ShotLogCreateRequest"];
export type MomentumBarPoint = Schemas["MomentumBarPoint"];
export type PlayerWPAEntry = Schemas["PlayerWPAEntry"];
export type PenaltyTakerEntry = Schemas["PenaltyTakerEntry"];
export type PenaltyShootoutDetail = Schemas["PenaltyShootoutDetail"];
export type KnockoutQualificationResult = Schemas["KnockoutQualificationResult"];
export type BayesianAdjustmentSummary = Schemas["BayesianAdjustmentSummary"];
export type GoalThreatOutlook = Schemas["GoalThreatOutlook"];
export type PitchZoneMetric = Schemas["PitchZoneMetric"];
export type TeamFinishingDiagnostic = Schemas["TeamFinishingDiagnostic"];
export type MatchAnalyticsResponse = Schemas["MatchAnalyticsResponse"];
export type SubstitutionImpactOption = Schemas["SubstitutionImpactOption"];
export type PlayerSwapRecommendation = Schemas["PlayerSwapRecommendation"];
export type SwapSimulateRequest = Schemas["SwapSimulateRequest"];
export type RosterUpdateRequest = Schemas["RosterUpdateRequest"];
export type CoachDecisionLabResponse = Schemas["CoachDecisionLabResponse"];
export type MatchSeed = Schemas["MatchSeed"];
export type MatchControlRequest = Schemas["MatchControlRequest"];
export type MatchEventCreateRequest = Schemas["MatchEventCreateRequest"];
export type NextGoalSwingPreview = Schemas["NextGoalSwingPreview"];
export type CasterTalkingPoint = Schemas["CasterTalkingPoint"];
export type BroadcastCasterDeskResponse = Schemas["BroadcastCasterDeskResponse"];
export type AlertRuleCreateRequest = Schemas["AlertRuleCreateRequest"];
export type AlertRuleResponse = Schemas["AlertRuleResponse"];
export type CalibrationReliabilityBin = Schemas["CalibrationReliabilityBin"];
export type CheckpointAccuracyItem = Schemas["CheckpointAccuracyItem"];
export type ModelCalibrationReport = Schemas["ModelCalibrationReport"];
export type ProspectiveMetrics = Schemas["ProspectiveMetrics"];
export type ProspectiveInplayMetrics = Schemas["ProspectiveInplayMetrics"];
export type ProspectiveScorecardResponse = Schemas["ProspectiveScorecardResponse"];

// Literal unions, read off the fields that carry them
export type MatchMode = MatchSummary["mode"];
export type EventType = MatchEvent["type"];
export type TeamSide = MatchEvent["team"];
export type MatchStatus = MatchSummary["status"];
export type ShotOutcome = ShotEvent["outcome"];
export type PlayerPosition = PlayerProfile["position"];
export type AlertMetric = AlertRuleResponse["metric"];
export type PitchZoneKey = PitchZoneMetric["zone"];
export type TalkingPointCategory = CasterTalkingPoint["category"];

export type Language = "vi" | "en";

// What-If runs on the device only (lib/offline/whatIf.ts): these types are the app's own, not the backend's
export type ScenarioIntentType =
  | "equalizer"
  | "hold_score"
  | "score_change"
  | "red_card"
  | "compound"
  | "inverse_goals"
  | "inverse_minute"
  | "custom_slider";

export interface ScenarioSpec {
  intent_type: ScenarioIntentType;
  target_minute: number;
  baseline_minute: number;
  compare_against_current: boolean;
  target_home_goals: number;
  target_away_goals: number;
  target_home_reds: number;
  target_away_reds: number;
  target_team: TeamSide | null;
  target_win_prob_threshold: number | null;
  parser_source: "rule_engine" | "slider";
  description_vi: string;
  description_en: string;
}

export interface WhatIfQueryRequest {
  question?: string;
  lang?: Language;
  added_time?: number | null;
  override_minute?: number | null;
  override_home_goals?: number | null;
  override_away_goals?: number | null;
  override_home_reds?: number | null;
  override_away_reds?: number | null;
}

export interface InverseThresholdSolution {
  achievable: boolean;
  threshold: number;
  team: TeamSide;
  required_additional_goals: number | null;
  required_minute: number | null;
  achieved_probability: number;
}

export interface WhatIfSimulationResponse {
  question: string;
  lang: Language;
  scenario: ScenarioSpec;
  baseline: TrajectoryQueryResult;
  counterfactual: TrajectoryQueryResult;
  deltas: MatchProbabilities;
  delta_matrix_11x11: number[][];
  ghost_ribbon: RibbonPoint[];
  survival_probability: number | null;
  inverse_solution: InverseThresholdSolution | null;
  answer_vi: string;
  answer_en: string;
  answer: string;
}

export type ChainStepEventType = "home_goal" | "away_goal" | "home_red" | "away_red" | "hold";

export interface ChainedScenarioStep {
  minute: number;
  event_type: ChainStepEventType;
}

export interface ChainedStepResult {
  step_index: number;
  minute: number;
  event_type: ChainStepEventType;
  label_vi: string;
  label_en: string;
  score_after: string;
  reds_after: string;
  probabilities_before: MatchProbabilities;
  probabilities_after: MatchProbabilities;
  step_deltas: MatchProbabilities;
  interval_survival_prob: number;
}

export interface ChainedWhatIfResponse {
  lang: Language;
  baseline: TrajectoryQueryResult;
  final_result: TrajectoryQueryResult;
  cumulative_deltas: MatchProbabilities;
  delta_matrix_11x11: number[][];
  steps: ChainedStepResult[];
  joint_hold_likelihood: number;
  ghost_ribbon: RibbonPoint[];
  summary_vi: string;
  summary_en: string;
}

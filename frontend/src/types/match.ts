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
export type TacticalPostureOption = Schemas["TacticalPostureOption"];
export type SubstitutionImpactOption = Schemas["SubstitutionImpactOption"];
export type PlayerSwapRecommendation = Schemas["PlayerSwapRecommendation"];
export type SwapSimulateRequest = Schemas["SwapSimulateRequest"];
export type RosterUpdateRequest = Schemas["RosterUpdateRequest"];
export type PivotMinutePoint = Schemas["PivotMinutePoint"];
export type CoachDecisionLabResponse = Schemas["CoachDecisionLabResponse"];
export type NextGoalSwingPreview = Schemas["NextGoalSwingPreview"];
export type CasterTalkingPoint = Schemas["CasterTalkingPoint"];
export type BroadcastCasterDeskResponse = Schemas["BroadcastCasterDeskResponse"];
export type ScenarioSpec = Schemas["ScenarioSpec"];
export type InverseThresholdSolution = Schemas["InverseThresholdSolution"];
export type WhatIfQueryRequest = Schemas["WhatIfQueryRequest"];
export type WhatIfSimulationResponse = Schemas["WhatIfSimulationResponse"];
export type ChainedScenarioStep = Schemas["ChainedScenarioStep"];
export type ChainedStepResult = Schemas["ChainedStepResult"];
export type ChainedWhatIfResponse = Schemas["ChainedWhatIfResponse"];
export type AlertRuleCreateRequest = Schemas["AlertRuleCreateRequest"];
export type AlertRuleResponse = Schemas["AlertRuleResponse"];
export type CalibrationReliabilityBin = Schemas["CalibrationReliabilityBin"];
export type CheckpointAccuracyItem = Schemas["CheckpointAccuracyItem"];
export type ModelCalibrationReport = Schemas["ModelCalibrationReport"];
export type ProspectiveMetrics = Schemas["ProspectiveMetrics"];
export type ProspectiveInplayMetrics = Schemas["ProspectiveInplayMetrics"];
export type ProspectiveScorecardResponse = Schemas["ProspectiveScorecardResponse"];

// Literal unions, read off the fields that carry them
export type Language = WhatIfSimulationResponse["lang"];
export type MatchMode = MatchSummary["mode"];
export type EventType = MatchEvent["type"];
export type TeamSide = MatchEvent["team"];
export type MatchStatus = MatchSummary["status"];
export type ShotOutcome = ShotEvent["outcome"];
export type PlayerPosition = PlayerProfile["position"];
export type ScenarioIntentType = ScenarioSpec["intent_type"];
export type ChainStepEventType = ChainedScenarioStep["event_type"];
export type AlertMetric = AlertRuleResponse["metric"];
export type PitchZoneKey = PitchZoneMetric["zone"];
export type PostureKey = TacticalPostureOption["posture"];
export type TalkingPointCategory = CasterTalkingPoint["category"];

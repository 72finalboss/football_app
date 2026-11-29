export type Language = "vi" | "en";
export type MatchMode = "live" | "replay" | "custom" | "external";
export type EventType = "goal" | "red_card";
export type TeamSide = "home" | "away";
export type MatchStatus = "pre_match" | "live" | "paused" | "ft";

export type ScenarioIntentType =
  | "equalizer"
  | "hold_score"
  | "score_change"
  | "red_card"
  | "compound"
  | "inverse_goals"
  | "inverse_minute"
  | "custom_slider";

export interface MatchEvent {
  id: string;
  minute: number;
  added_minute: number;
  type: EventType;
  team: TeamSide;
  player: string;
  detail_vi: string;
  detail_en: string;
}

export interface MatchStateSnapshot {
  home_goals: number;
  away_goals: number;
  home_reds: number;
  away_reds: number;
}

export interface RemainingXG {
  home: number;
  away: number;
}

export interface MatchProbabilities {
  home_win: number;
  draw: number;
  away_win: number;
}

export interface ExactScoreProbability {
  score: string;
  home_goals: number;
  away_goals: number;
  probability: number;
}

export interface TrajectoryQueryResult {
  minute: number;
  added_time: number;
  phi_time: number;
  state: MatchStateSnapshot;
  remaining_xg: RemainingXG;
  probabilities: MatchProbabilities;
  score_matrix_11x11: number[][];
  top_exact_scores: ExactScoreProbability[];
}

export interface RibbonPoint {
  minute: number;
  label: string;
  home_win: number;
  draw: number;
  away_win: number;
  home_goals: number;
  away_goals: number;
  home_reds: number;
  away_reds: number;
  event_id?: string | null;
  is_post_event?: boolean;
}

export interface EventTimelineMarker {
  event: MatchEvent;
  score_after: string;
  prob_before: MatchProbabilities;
  prob_after: MatchProbabilities;
  home_win_swing: number;
  away_win_swing: number;
  summary_vi: string;
  summary_en: string;
}

export interface MatchSummary {
  match_id: string;
  mode: MatchMode;
  league_vi: string;
  league_en: string;
  home_team: string;
  away_team: string;
  home_short: string;
  away_short: string;
  home_color: string;
  away_color: string;
  lambda_home_pre: number;
  lambda_away_pre: number;
  current_minute: number;
  total_minutes: number;
  added_time: number;
  status: MatchStatus;
  playback_speed: number;
  state: MatchStateSnapshot;
  probabilities: MatchProbabilities;
  headline_vi: string;
  headline_en: string;
}

export interface MatchFullStateResponse {
  match: MatchSummary;
  events: MatchEvent[];
  markers: EventTimelineMarker[];
  ribbon: RibbonPoint[];
  current_query: TrajectoryQueryResult;
}

export interface CustomMatchCreateRequest {
  home_team: string;
  away_team: string;
  league_vi?: string;
  league_en?: string;
  lambda_home_pre?: number;
  lambda_away_pre?: number;
  odds_home?: number;
  odds_draw?: number;
  odds_away?: number;
  initial_minute: number;
  home_goals: number;
  away_goals: number;
  home_reds: number;
  away_reds: number;
  added_time: number;
  auto_tick?: boolean;
}

export interface OddsConvertResponse {
  lambda_home_pre: number;
  lambda_away_pre: number;
  fair_probabilities: MatchProbabilities;
  fitted_probabilities: MatchProbabilities;
  overround_pct: number;
}

export interface ScenarioSpec {
  intent_type: ScenarioIntentType;
  target_minute: number;
  baseline_minute: number;
  compare_against_current: boolean;
  target_home_goals: number;
  target_away_goals: number;
  target_home_reds: number;
  target_away_reds: number;
  target_team?: TeamSide | null;
  target_win_prob_threshold?: number | null;
  parser_source: "rule_engine" | "llm_fallback" | "slider";
  confidence: number;
  description_vi: string;
  description_en: string;
}

export interface InverseThresholdSolution {
  achievable: boolean;
  threshold: number;
  team: TeamSide;
  required_additional_goals?: number | null;
  required_minute?: number | null;
  achieved_probability: number;
}

export interface WhatIfQueryRequest {
  question?: string;
  lang: Language;
  added_time?: number;
  override_minute?: number;
  override_home_goals?: number;
  override_away_goals?: number;
  override_home_reds?: number;
  override_away_reds?: number;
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
  survival_probability?: number | null;
  inverse_solution?: InverseThresholdSolution | null;
  answer_vi: string;
  answer_en: string;
  answer: string;
}

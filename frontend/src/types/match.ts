export type Language = "vi" | "en";
export type MatchMode = "live" | "replay" | "custom" | "external";
export type EventType = "goal" | "red_card";
export type TeamSide = "home" | "away";
export type MatchStatus = "pre_match" | "live" | "paused" | "ft";
export type ShotOutcome = "goal" | "saved" | "blocked" | "off_target";
export type PlayerPosition = "GK" | "DF" | "MF" | "FW";

export type ScenarioIntentType =
  | "equalizer"
  | "hold_score"
  | "score_change"
  | "red_card"
  | "compound"
  | "inverse_goals"
  | "inverse_minute"
  | "custom_slider";

export type ChainStepEventType =
  | "home_goal"
  | "away_goal"
  | "home_red"
  | "away_red"
  | "hold";

export type AlertMetric =
  | "home_win_prob"
  | "draw_prob"
  | "away_win_prob"
  | "goal_next_10m"
  | "home_concede_10m"
  | "away_concede_10m"
  | "extra_time_prob";

export type PitchZoneKey =
  | "central_box"
  | "left_channel"
  | "right_channel"
  | "long_range";

export type PostureKey =
  | "low_block"
  | "balanced"
  | "high_press"
  | "all_out_attack";

export type TalkingPointCategory =
  | "scoreline"
  | "breaking"
  | "next_goal"
  | "finishing"
  | "momentum"
  | "knockout"
  | "coach_call"
  | "mvp";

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

export interface LiveTacticalStats {
  home_xg: number;
  away_xg: number;
  home_shots: number;
  away_shots: number;
  home_sot: number;
  away_sot: number;
  home_big_chances: number;
  away_big_chances: number;
  home_possession: number;
  away_possession: number;
  home_dangerous_attacks: number;
  away_dangerous_attacks: number;
  home_corners: number;
  away_corners: number;
  home_shots_10m?: number;
  away_shots_10m?: number;
  home_xg_5m_decay?: number;
  away_xg_5m_decay?: number;
  home_xg_15m_decay?: number;
  away_xg_15m_decay?: number;
  home_box_shots_15m?: number;
  away_box_shots_15m?: number;
  home_field_tilt_15m?: number | null;
}

export interface KnockoutConfig {
  enabled: boolean;
  is_two_leg: boolean;
  first_leg_home_goals: number;
  first_leg_away_goals: number;
  home_penalty_skill: number;
}

export interface MatchRadarSummary {
  upset_score: number;
  late_goal_tension_10m: number;
  tactical_surge_mult: number;
  tactical_surge_team: string;
  tags: string[];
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

export interface ScorelinePredictionSummary {
  most_likely_score: ExactScoreProbability;
  top_5_scores: ExactScoreProbability[];
  projected_final_goals: RemainingXG;
  projected_final_xg: RemainingXG;
  score_grid_6x6: number[][];
  grid_labels: string[];
}

export interface TrajectoryQueryResult {
  minute: number;
  added_time: number;
  phi_time: number;
  bayesian_multiplier_home: number;
  bayesian_multiplier_away: number;
  state: MatchStateSnapshot;
  remaining_xg: RemainingXG;
  probabilities: MatchProbabilities;
  score_matrix_11x11: number[][];
  top_exact_scores: ExactScoreProbability[];
  scoreline_prediction?: ScorelinePredictionSummary | null;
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

export interface PlayerProfile {
  player_id: string;
  name: string;
  team: TeamSide;
  jersey?: number | null;
  position: PlayerPosition;
  is_starter: boolean;
  is_on_pitch: boolean;
  minutes_played: number;
  fatigue_factor: number;
  xg_per90: number;
  xa_per90: number;
  defensive_impact_per90: number;
  penalty_conversion: number;
  gk_penalty_save_pct: number;
  source: string;
}

export interface TeamSeasonStatsInput {
  matches_played: number;
  goals_for?: number | null;
  goals_against?: number | null;
  xg_for_per90?: number | null;
  xga_per90?: number | null;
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
  most_likely_score?: ExactScoreProbability | null;
  projected_final_goals?: RemainingXG | null;
  telemetry_source?: string;
  auto_polling_seconds?: number | null;
  headline_vi: string;
  headline_en: string;
  live_stats: LiveTacticalStats;
  knockout: KnockoutConfig;
  radar: MatchRadarSummary;
  var_rollback_depth?: number;
  var_rollback_count?: number;
  last_var_notice_vi?: string;
  last_var_notice_en?: string;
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
  home_attack?: number;
  home_defense?: number;
  away_attack?: number;
  away_defense?: number;
  home_season_stats?: TeamSeasonStatsInput;
  away_season_stats?: TeamSeasonStatsInput;
  league_avg_goals?: number;
  initial_minute: number;
  home_goals: number;
  away_goals: number;
  home_reds: number;
  away_reds: number;
  added_time: number;
  auto_tick?: boolean;
  knockout?: KnockoutConfig;
  roster?: PlayerProfile[];
  roster_csv?: string;
}

export interface TeamStrengthConvertResponse {
  lambda_home_pre: number;
  lambda_away_pre: number;
  kickoff_probabilities: MatchProbabilities;
  most_likely_score?: ExactScoreProbability | null;
  top_scores?: ExactScoreProbability[];
  rating_summary_vi: string;
  rating_summary_en: string;
}

export interface ExternalSyncRequest {
  leagues?: string[];
  date?: string;
}

export interface StatsBombSeasonEntry {
  competition_id: number;
  season_id: number;
  competition_name: string;
  season_name: string;
  country_name: string;
  competition_gender: string;
  label: string;
  is_featured: boolean;
}

export interface StatsBombCatalogEntry {
  statsbomb_match_id: number;
  competition_id: number;
  season_id: number;
  competition_name: string;
  match_date: string;
  stage: string;
  home_team: string;
  away_team: string;
  home_score: number;
  away_score: number;
  is_bundled: boolean;
}

export interface StatsBombImportRequest {
  statsbomb_match_id: number;
  competition_id: number;
  season_id: number;
  initial_minute?: number;
}

export interface TeamPresetEntry {
  team_id: string;
  team_name: string;
  league_code: string;
  league_name: string;
  season: string;
  matches_played: number;
  goals_for: number;
  goals_against: number;
  glm_attack?: number | null;
  glm_defense?: number | null;
}

export interface ShotEvent {
  id: string;
  minute: number;
  team: TeamSide;
  player: string;
  x: number;
  y: number;
  xg: number;
  outcome: ShotOutcome;
  body_part: string;
  distance_m?: number | null;
  goal_angle_deg?: number | null;
  is_header?: boolean;
  is_set_piece?: boolean;
  is_penalty?: boolean;
  under_pressure?: boolean;
  wpa_swing?: number;
  xg_source?: string;
}

export interface ShotLogCreateRequest {
  minute?: number;
  team: TeamSide;
  player?: string;
  x: number;
  y: number;
  outcome: ShotOutcome;
  is_header?: boolean;
  is_set_piece?: boolean;
  is_penalty?: boolean;
  under_pressure?: boolean;
}

export interface MomentumBarPoint {
  minute: number;
  pressure: number;
}

export interface PlayerWPAEntry {
  player: string;
  team: TeamSide;
  goals: number;
  red_cards: number;
  shots: number;
  xg: number;
  total_wpa: number;
  peak_moment_minute?: number | null;
  peak_moment_vi: string;
  peak_moment_en: string;
}

export interface PenaltyTakerEntry {
  order: number;
  player: string;
  position: string;
  base_conversion: number;
  effective_conversion: number;
}

export interface PenaltyShootoutDetail {
  home_shootout_win_prob: number;
  away_shootout_win_prob: number;
  sudden_death_prob: number;
  home_gk_name: string;
  away_gk_name: string;
  home_gk_save_pct: number;
  away_gk_save_pct: number;
  home_takers: PenaltyTakerEntry[];
  away_takers: PenaltyTakerEntry[];
  source: string;
}

export interface KnockoutQualificationResult {
  enabled: boolean;
  is_two_leg: boolean;
  aggregate_home: number;
  aggregate_away: number;
  first_leg_home_goals: number;
  first_leg_away_goals: number;
  home_qualify_prob: number;
  away_qualify_prob: number;
  extra_time_prob: number;
  penalties_prob: number;
  home_qualify_90: number;
  away_qualify_90: number;
  home_qualify_et: number;
  away_qualify_et: number;
  home_qualify_pens: number;
  away_qualify_pens: number;
  shootout_detail?: PenaltyShootoutDetail | null;
}

export interface BayesianAdjustmentSummary {
  lambda_home_prior: number;
  lambda_away_prior: number;
  lambda_home_posterior: number;
  lambda_away_posterior: number;
  multiplier_home: number;
  multiplier_away: number;
  live_weight: number;
  signal_summary_vi: string;
  signal_summary_en: string;
}

export interface GoalThreatOutlook {
  next_5m: number;
  next_10m: number;
  next_15m: number;
  home_concede_10m: number;
  away_concede_10m: number;
  next_goal_home: number;
  next_goal_away: number;
  no_more_goals: number;
  home_clean_sheet: number;
  away_clean_sheet: number;
}

export interface PitchZoneMetric {
  zone: PitchZoneKey;
  label_vi: string;
  label_en: string;
  home_shots: number;
  away_shots: number;
  home_xg: number;
  away_xg: number;
  home_share_pct: number;
  away_share_pct: number;
}

export interface TeamFinishingDiagnostic {
  team: TeamSide;
  goals: number;
  xg: number;
  finishing_delta: number;
  shots: number;
  sot: number;
  big_chances: number;
  xg_per_shot: number;
  primary_zone_vi: string;
  primary_zone_en: string;
  verdict_vi: string;
  verdict_en: string;
}

export interface MatchAnalyticsResponse {
  match_id: string;
  minute: number;
  live_stats: LiveTacticalStats;
  bayesian: BayesianAdjustmentSummary;
  goal_threat: GoalThreatOutlook;
  momentum_wave: MomentumBarPoint[];
  shots: ShotEvent[];
  pitch_zones: PitchZoneMetric[];
  home_finishing: TeamFinishingDiagnostic;
  away_finishing: TeamFinishingDiagnostic;
  wpa_leaderboard: PlayerWPAEntry[];
  mvp?: PlayerWPAEntry | null;
  knockout: KnockoutQualificationResult;
  roster?: PlayerProfile[];
}

export interface TacticalPostureOption {
  posture: PostureKey;
  label_vi: string;
  label_en: string;
  formation_hint: string;
  attack_mult: number;
  defense_mult: number;
  sample_minutes?: number;
  win_prob: number;
  draw_prob: number;
  loss_prob: number;
  win_delta: number;
  not_lose_delta: number;
  clean_sheet_prob: number;
  concede_10m_prob: number;
  qualify_prob?: number | null;
  qualify_delta?: number | null;
  is_recommended: boolean;
  rationale_vi: string;
  rationale_en: string;
}

export interface SubstitutionImpactOption {
  sub_key: string;
  label_vi: string;
  label_en: string;
  role_tag: string;
  attack_delta_pct: number;
  defense_delta_pct: number;
  win_prob: number;
  win_delta: number;
  concede_10m_delta: number;
  qualify_delta?: number | null;
  summary_vi: string;
  summary_en: string;
}

export interface PlayerSwapRecommendation {
  swap_id: string;
  starter_out: PlayerProfile;
  sub_in: PlayerProfile;
  starter_fatigue_pct: number;
  attack_mult: number;
  defense_mult: number;
  attack_delta_pct: number;
  defense_delta_pct: number;
  win_prob: number;
  win_delta: number;
  concede_10m_delta: number;
  qualify_delta?: number | null;
  projected_goals_delta: number;
  rationale_vi: string;
  rationale_en: string;
}

export interface SwapSimulateRequest {
  side: TeamSide;
  player_out_id: string;
  player_in_id: string;
  apply_to_match?: boolean;
}

export interface RosterUpdateRequest {
  roster?: PlayerProfile[];
  csv_text?: string;
}

export interface PivotMinutePoint {
  minute: number;
  low_block_win: number;
  balanced_win: number;
  high_press_win: number;
  optimal_posture: PostureKey;
}

export interface CoachDecisionLabResponse {
  match_id: string;
  minute: number;
  focus_side: TeamSide;
  focus_team: string;
  opponent_team: string;
  baseline_win_prob: number;
  baseline_draw_prob: number;
  baseline_loss_prob: number;
  baseline_qualify_prob?: number | null;
  recommended_posture: PostureKey;
  headline_call_vi: string;
  headline_call_en: string;
  optimal_lockdown_minute?: number | null;
  posture_source?: string;
  postures: TacticalPostureOption[];
  substitutions: SubstitutionImpactOption[];
  player_swaps?: PlayerSwapRecommendation[];
  on_pitch_roster?: PlayerProfile[];
  bench_roster?: PlayerProfile[];
  pivot_curve: PivotMinutePoint[];
}

export interface NextGoalSwingPreview {
  baseline: MatchProbabilities;
  if_home_scores: MatchProbabilities;
  if_away_scores: MatchProbabilities;
  home_goal_swing_pct: number;
  away_goal_swing_pct: number;
  home_qualify_if_home_scores?: number | null;
  home_qualify_if_away_scores?: number | null;
  summary_vi: string;
  summary_en: string;
}

export interface CasterTalkingPoint {
  id: string;
  category: TalkingPointCategory;
  priority: number;
  badge_vi: string;
  badge_en: string;
  headline_vi: string;
  headline_en: string;
  script_vi: string;
  script_en: string;
  metric_highlight: string;
}

export interface BroadcastCasterDeskResponse {
  match_id: string;
  minute: number;
  home_team: string;
  away_team: string;
  home_short: string;
  away_short: string;
  score_text: string;
  next_goal_swing: NextGoalSwingPreview;
  talking_points: CasterTalkingPoint[];
  briefing_markdown_vi: string;
  briefing_markdown_en: string;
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
  target_prob_threshold?: number | null;
  parser_source: string;
  confidence: number;
  description_vi: string;
  description_en: string;
}

export interface InverseThresholdSolution {
  target_team: TeamSide;
  target_prob: number;
  required_additional_goals?: number | null;
  required_minute?: number | null;
  achievable: boolean;
  achieved_prob: number;
}

export interface WhatIfQueryRequest {
  question?: string;
  lang: Language;
  override_minute?: number;
  override_home_goals?: number;
  override_away_goals?: number;
  override_home_reds?: number;
  override_away_reds?: number;
  added_time?: number;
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

export interface AlertRuleCreateRequest {
  match_id: string;
  metric: AlertMetric;
  operator: "lt" | "gt";
  threshold: number;
  note: string;
}

export interface AlertRuleResponse {
  id: number;
  match_id: string;
  metric: AlertMetric;
  operator: "lt" | "gt";
  threshold: number;
  note: string;
  triggered: boolean;
  triggered_minute?: number | null;
  current_value?: number | null;
  created_at: string;
}

export interface CalibrationReliabilityBin {
  bin_label: string;
  predicted_mean: number;
  observed_freq: number;
  count: number;
}

export interface CheckpointAccuracyItem {
  minute: number;
  top1_exact_pct: number;
  top3_exact_pct: number;
  goal_mae: number;
  brier: number;
}

export interface ModelCalibrationReport {
  schema_version: string;
  dataset_summary: {
    source?: string;
    competitions?: string[];
    total_matches?: number;
    train_matches?: number;
    test_matches?: number;
    total_shots_fitted?: number;
    total_pitch_events?: number;
  };
  dixon_coles_rho: number;
  bayesian_prior_kappa: number;
  extra_time_intensity_factor: number;
  time_intensity_15min_shares: number[];
  shot_xg_brier: number;
  shot_xg_roc_auc: number;
  shot_xg_pr_auc?: number;
  shot_xg_f1_max?: number;
  penalty_conversion_rate: number;
  multiclass_brier: number;
  multiclass_log_loss: number;
  rps_overall?: number;
  rps_inplay?: number;
  macro_f1_overall?: number;
  weighted_f1_overall?: number;
  macro_roc_auc_overall?: number;
  macro_f1_inplay?: number;
  macro_roc_auc_inplay?: number;
  calibration_ece?: number;
  exact_score_top1_prematch_pct: number;
  exact_score_top3_prematch_pct: number;
  goal_mae_prematch: number;
  exact_score_top1_inplay_pct: number;
  exact_score_top3_inplay_pct: number;
  goal_mae_inplay: number;
  checkpoint_accuracy: CheckpointAccuracyItem[];
  reliability_bins: CalibrationReliabilityBin[];
  formation_postures: Record<string, { attack_mult: number; defense_mult: number; sample_minutes: number }>;
}

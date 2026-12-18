// The offline adapter: what the app shows for a server match when the backend is unreachable, and what always runs
// on the device (What-If, shot xG previews, the calibration report). Only lib/apiClient.ts talks to it. Matches made
// and played on the device live in lib/local/.
import type {
  AlertRuleResponse,
  BroadcastCasterDeskResponse,
  ChainedScenarioStep,
  ChainedWhatIfResponse,
  CoachDecisionLabResponse,
  Language,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchSummary,
  ModelCalibrationReport,
  StatsBombSeasonEntry,
  TeamPresetEntry,
  TeamSeasonStatsInput,
  TeamSide,
  TeamStrengthConvertResponse,
  TrajectoryQueryResult,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import {
  CALIBRATED,
  convertSeasonStats,
  shotGeometryXg,
  type ShotFlags,
  type ShotGeometry,
} from "./engine";
import { MatchSnapshot, queryAtMinute, type OfflineMatchSeed, type TrajectoryQueryParams } from "./match";
import { engineOf } from "./panels";
import { runChainedWhatIf, runWhatIf } from "./whatIf";

// A backend match seen while the backend is unreachable: rebuilt from the last state the app received (its length
// and stoppage as known then stand for its own: `clockAt` gives the same figures from them)
function seedFromFullState(fs: MatchFullStateResponse): OfflineMatchSeed {
  const { state: _state, probabilities: _probabilities, ...summary } = fs.match;
  return {
    shots: [],
    minuteTelemetry: {},
    statsHistory: [],
    roster: [],
    substitutions: [],
    shootoutTakers: {},
    rateMult: { home: 1, away: 1 },
    shootout: false,
    summary,
    allEvents: fs.events,
    manualStateOverride: fs.events.length === 0 ? fs.match.state : null,
    manualStatsOverride: fs.match.live_stats,
  };
}

function snapshotOf(fs: MatchFullStateResponse): MatchSnapshot {
  return new MatchSnapshot(seedFromFullState(fs));
}

// backend GET /model/calibration, built from the same calibrated_params.json
function calibrationReport(): ModelCalibrationReport {
  const cal = CALIBRATED;
  const xg = cal.shot_xg_logistic;
  const bt = cal.backtest_metrics;
  return {
    schema_version: cal.schema_version,
    dataset_summary: cal.dataset_summary,
    dixon_coles_rho: cal.dixon_coles_rho,
    bayesian_prior_kappa: cal.bayesian_prior_kappa,
    extra_time_intensity_factor: cal.extra_time_intensity_factor,
    time_intensity_15min_shares: cal.time_intensity_15min_shares,
    shot_xg_brier: xg.out_of_sample_brier,
    shot_xg_roc_auc: xg.out_of_sample_roc_auc,
    shot_xg_pr_auc: xg.out_of_sample_pr_auc,
    shot_xg_f1_max: xg.out_of_sample_f1_max,
    penalty_conversion_rate: xg.penalty_conversion_rate,
    multiclass_brier: bt.multiclass_brier,
    multiclass_log_loss: bt.multiclass_log_loss,
    rps_overall: bt.rps_overall,
    rps_inplay: bt.rps_inplay,
    macro_f1_overall: bt.macro_f1_overall,
    weighted_f1_overall: bt.weighted_f1_overall,
    macro_roc_auc_overall: bt.macro_roc_auc_overall,
    macro_f1_inplay: bt.macro_f1_inplay,
    macro_roc_auc_inplay: bt.macro_roc_auc_inplay,
    calibration_ece: bt.calibration_ece,
    exact_score_top1_prematch_pct: bt.exact_score_top1_prematch_pct,
    exact_score_top3_prematch_pct: bt.exact_score_top3_prematch_pct,
    goal_mae_prematch: bt.goal_mae_prematch,
    exact_score_top1_inplay_pct: bt.exact_score_top1_inplay_pct,
    exact_score_top3_inplay_pct: bt.exact_score_top3_inplay_pct,
    goal_mae_inplay: bt.goal_mae_inplay,
    checkpoint_accuracy: bt.checkpoint_accuracy,
    reliability_bins: bt.reliability_bins,
  };
}

const STATSBOMB_SEASONS: StatsBombSeasonEntry[] = [
  { competition_id: 55, season_id: 282, competition_name: "UEFA Euro", season_name: "2024", country_name: "Europe", competition_gender: "male", label: "UEFA Euro · 2024", is_featured: true },
  { competition_id: 43, season_id: 106, competition_name: "FIFA World Cup", season_name: "2022", country_name: "International", competition_gender: "male", label: "FIFA World Cup · 2022", is_featured: true },
  { competition_id: 223, season_id: 282, competition_name: "Copa America", season_name: "2024", country_name: "South America", competition_gender: "male", label: "Copa America · 2024", is_featured: true },
  { competition_id: 1267, season_id: 107, competition_name: "African Cup of Nations", season_name: "2023", country_name: "Africa", competition_gender: "male", label: "African Cup of Nations · 2023", is_featured: true },
  { competition_id: 2, season_id: 27, competition_name: "Premier League", season_name: "2015/2016", country_name: "England", competition_gender: "male", label: "Premier League · 2015/2016", is_featured: true },
  { competition_id: 11, season_id: 27, competition_name: "La Liga", season_name: "2015/2016", country_name: "Spain", competition_gender: "male", label: "La Liga · 2015/2016", is_featured: true },
  { competition_id: 9, season_id: 281, competition_name: "1. Bundesliga", season_name: "2023/2024", country_name: "Germany", competition_gender: "male", label: "1. Bundesliga · 2023/2024", is_featured: true },
  { competition_id: 16, season_id: 4, competition_name: "Champions League", season_name: "2018/2019", country_name: "Europe", competition_gender: "male", label: "Champions League · 2018/2019", is_featured: true },
  { competition_id: 16, season_id: 1, competition_name: "Champions League", season_name: "2017/2018", country_name: "Europe", competition_gender: "male", label: "Champions League · 2017/2018", is_featured: true },
  { competition_id: 16, season_id: 37, competition_name: "Champions League", season_name: "2004/2005", country_name: "Europe", competition_gender: "male", label: "Champions League · 2004/2005", is_featured: true },
];

export const offlineAdapter = {
  analytics(fs: MatchFullStateResponse): MatchAnalyticsResponse {
    return snapshotOf(fs).analytics();
  },

  coachLab(fs: MatchFullStateResponse, side: TeamSide): CoachDecisionLabResponse {
    return snapshotOf(fs).coachLab(side);
  },

  broadcastDesk(fs: MatchFullStateResponse): BroadcastCasterDeskResponse {
    return snapshotOf(fs).broadcastDesk();
  },

  trajectoryQuery(fs: MatchFullStateResponse, params: TrajectoryQueryParams): TrajectoryQueryResult {
    return queryAtMinute(seedFromFullState(fs), params);
  },

  whatIf(match: MatchSummary, req: WhatIfQueryRequest): WhatIfSimulationResponse {
    return runWhatIf(match, req);
  },

  chainedWhatIf(match: MatchSummary, steps: ChainedScenarioStep[], lang: Language): ChainedWhatIfResponse {
    return runChainedWhatIf(
      {
        engine: engineOf(match),
        currentMinute: match.current_minute,
        state: match.state,
        homeTeam: match.home_team,
        awayTeam: match.away_team,
        addedTime: match.added_time,
      },
      steps,
      lang
    );
  },

  convertStrength(home: TeamSeasonStatsInput, away: TeamSeasonStatsInput): TeamStrengthConvertResponse {
    return convertSeasonStats(home, away);
  },

  shotXgPreview(x: number, y: number, team: TeamSide, flags: ShotFlags): ShotGeometry {
    return shotGeometryXg(x, y, team, flags);
  },

  calibrationReport,

  statsBombSeasons(): StatsBombSeasonEntry[] {
    return STATSBOMB_SEASONS;
  },

  statsBombCatalog(): [] {
    return [];
  },

  teamPresets(): TeamPresetEntry[] {
    // Season records come only from the backend's OpenFootball feed: none are invented offline
    return [];
  },

  alerts(): AlertRuleResponse[] {
    return [];
  },
};

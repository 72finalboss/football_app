// The offline adapter: what the app shows when the backend is unreachable (and for matches created offline). Only
// lib/apiClient.ts talks to it.
import type {
  AlertRuleResponse,
  BroadcastCasterDeskResponse,
  ChainedScenarioStep,
  ChainedWhatIfResponse,
  CoachDecisionLabResponse,
  CustomMatchCreateRequest,
  KnockoutConfig,
  Language,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchEvent,
  MatchFullStateResponse,
  MatchStateSnapshot,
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
  DEFAULT_ADDED_TIME,
  GLOBAL_GOALS,
  convertSeasonStats,
  pyFixed,
  pyRound,
  shotGeometryXg,
  type ShotFlags,
  type ShotGeometry,
} from "./engine";
import { MatchSnapshot, buildFullState, queryAtMinute, type OfflineMatchSeed, type TrajectoryQueryParams } from "./match";
import { engineOf } from "./panels";
import { runChainedWhatIf, runWhatIf } from "./whatIf";

const OFFLINE_ID_PREFIX = "offline-";

export function isOfflineMatchId(matchId: string): boolean {
  return matchId.startsWith(OFFLINE_ID_PREFIX);
}

const NO_STATS: LiveTacticalStats = {
  home_xg: 0,
  away_xg: 0,
  home_shots: 0,
  away_shots: 0,
  home_sot: 0,
  away_sot: 0,
  home_possession: 50,
  away_possession: 50,
  home_corners: 0,
  away_corners: 0,
  home_shots_10m: 0,
  away_shots_10m: 0,
  home_xg_5m_decay: 0,
  away_xg_5m_decay: 0,
  home_xg_15m_decay: 0,
  away_xg_15m_decay: 0,
  home_box_shots_15m: 0,
  away_box_shots_15m: 0,
  home_field_tilt_15m: null,
};

const NO_KNOCKOUT: KnockoutConfig = {
  enabled: false,
  is_two_leg: false,
  first_leg_home_goals: 0,
  first_leg_away_goals: 0,
  home_penalty_skill: 0.5,
};

// Offline mode bundles no matches (hand-typed copies of real matches are not real data); custom matches created
// while offline live here for the session.
const OFFLINE_MATCH_SEEDS: Record<string, OfflineMatchSeed> = {};

/** A seed's fields beyond its summary and events, for a match the source knows nothing more about. */
function bareSeedFields(): Omit<OfflineMatchSeed, "summary" | "allEvents" | "manualStateOverride" | "manualStatsOverride"> {
  return {
    shots: [],
    minuteTelemetry: {},
    statsHistory: [],
    roster: [],
    substitutions: [],
    shootoutTakers: {},
    rateMult: { home: 1, away: 1 },
    shootout: false,
  };
}

// A backend match seen while the backend is unreachable: rebuilt from the last state the app received (its length
// and stoppage as known then stand for its own: `clockAt` gives the same figures from them)
function seedFromFullState(fs: MatchFullStateResponse): OfflineMatchSeed {
  const { state: _state, probabilities: _probabilities, ...summary } = fs.match;
  return {
    ...bareSeedFields(),
    summary,
    allEvents: fs.events,
    manualStateOverride: fs.events.length === 0 ? fs.match.state : null,
    manualStatsOverride: fs.match.live_stats,
  };
}

function snapshotOf(fs: MatchFullStateResponse): MatchSnapshot {
  return new MatchSnapshot(seedFor(fs));
}

function seedFor(fs: MatchFullStateResponse): OfflineMatchSeed {
  return OFFLINE_MATCH_SEEDS[fs.match.match_id] ?? seedFromFullState(fs);
}

// backend live_feed_ingestor._make_short
function shortName(name: string): string {
  const known: Record<string, string> = {
    spain: "ESP",
    england: "ENG",
    germany: "GER",
    argentina: "ARG",
    france: "FRA",
    "ac milan": "MIL",
    liverpool: "LIV",
    "real madrid": "RMA",
  };
  const low = name.trim().toLowerCase();
  if (known[low]) return known[low];
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    const code = words
      .slice(0, 3)
      .map((w) => w[0])
      .join("")
      .toUpperCase();
    if (code.length >= 2) return code;
  }
  const letters = [...name].filter((ch) => /[\p{L}\p{N}]/u.test(ch)).join("");
  return (letters.slice(0, 3) || "FC").toUpperCase();
}

// backend LiveMatchManager.create_custom_match
function createCustomMatch(req: CustomMatchCreateRequest): MatchFullStateResponse {
  const solved =
    req.home_season_stats && req.away_season_stats ? convertSeasonStats(req.home_season_stats, req.away_season_stats) : null;
  // nothing known about the teams -> the fitted average home / away goals
  const lamH = solved ? solved.lambda_home_pre : req.lambda_home_pre || GLOBAL_GOALS[0];
  const lamA = solved ? solved.lambda_away_pre : req.lambda_away_pre || GLOBAL_GOALS[1];
  const id = `${OFFLINE_ID_PREFIX}${Math.floor(Math.random() * 0x100000000).toString(16).padStart(8, "0")}`;
  const homeTeam = req.home_team.trim();
  const awayTeam = req.away_team.trim();
  // the request schema's defaults
  const initialMinute = req.initial_minute ?? 0;
  const start: MatchStateSnapshot = {
    home_goals: req.home_goals ?? 0,
    away_goals: req.away_goals ?? 0,
    home_reds: req.home_reds ?? 0,
    away_reds: req.away_reds ?? 0,
  };

  // the score / red cards at the start minute become events (their exact minutes are unknown: spread evenly)
  const seedEvents: MatchEvent[] = [];
  const counts: [number, MatchEvent["type"], TeamSide, string][] = [
    [start.home_goals, "goal", "home", "hg"],
    [start.away_goals, "goal", "away", "ag"],
    [start.home_reds, "red_card", "home", "hr"],
    [start.away_reds, "red_card", "away", "ar"],
  ];
  const totalItems = counts.reduce((acc, [n]) => acc + n, 0);
  if (initialMinute > 0 && totalItems > 0) {
    const spacing = Math.max(1, initialMinute / (totalItems + 1));
    let cursor = spacing;
    for (const [n, type, team, tag] of counts) {
      for (let k = 0; k < n; k++) {
        seedEvents.push({
          id: `${id}-${tag}-${k}`,
          minute: pyRound(Math.min(initialMinute, cursor), 1),
          added_minute: 0,
          type,
          team,
          player: team === "home" ? req.home_team : req.away_team,
          detail_vi: "",
          detail_en: "",
        });
        cursor += spacing;
      }
    }
  }

  const lam = `λ₀ = (${pyFixed(lamH, 2)}, ${pyFixed(lamA, 2)})`;
  const seed: OfflineMatchSeed = {
    summary: {
      match_id: id,
      mode: "custom",
      league_vi: req.league_vi ?? "Trận Đấu Tự Tạo",
      league_en: req.league_en ?? "Custom Match Tracker",
      home_team: homeTeam,
      away_team: awayTeam,
      home_short: shortName(req.home_team),
      away_short: shortName(req.away_team),
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: lamH,
      lambda_away_pre: lamA,
      current_minute: initialMinute,
      total_minutes: 90,
      added_time: req.added_time ?? DEFAULT_ADDED_TIME,
      status: "paused",
      playback_speed: 1,
      telemetry_source: solved ? "season_stats" : "custom_xg",
      auto_polling_seconds: null,
      feed_stale_seconds: null,
      feed_note_vi: null,
      feed_note_en: null,
      headline_vi: lam,
      headline_en: lam,
      live_stats: NO_STATS,
      knockout: { ...NO_KNOCKOUT, ...req.knockout },
      radar: { upset_score: 0, late_goal_tension_10m: 0, tactical_surge_mult: 1, tactical_surge_team: "", tags: [] },
      var_rollback_depth: 0,
      var_rollback_count: 0,
      last_var_notice_vi: "",
      last_var_notice_en: "",
      prior: null,
    },
    ...bareSeedFields(),
    allEvents: seedEvents,
    manualStateOverride: start,
    manualStatsOverride: null,
  };
  OFFLINE_MATCH_SEEDS[id] = seed;
  return buildFullState(seed);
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
  matchList(): MatchSummary[] {
    return Object.values(OFFLINE_MATCH_SEEDS).map((s) => buildFullState(s).match);
  },

  /** Only matches that exist offline: an unknown id must not turn into a different match. */
  matchState(matchId: string): MatchFullStateResponse | null {
    const seed = OFFLINE_MATCH_SEEDS[matchId];
    return seed ? buildFullState(seed) : null;
  },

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
    return queryAtMinute(seedFor(fs), params);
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

  createCustomMatch,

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

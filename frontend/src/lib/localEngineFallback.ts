import type {
  AlertRuleResponse,
  BroadcastCasterDeskResponse,
  CasterTalkingPoint,
  ChainedScenarioStep,
  ChainedStepResult,
  ChainedWhatIfResponse,
  CoachDecisionLabResponse,
  CustomMatchCreateRequest,
  EventTimelineMarker,
  ExactScoreProbability,
  GoalThreatOutlook,
  KnockoutConfig,
  KnockoutQualificationResult,
  Language,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchEvent,
  MatchFullStateResponse,
  MatchProbabilities,
  MatchStateSnapshot,
  MatchSummary,
  ModelCalibrationReport,
  MomentumBarPoint,
  PenaltyShootoutDetail,
  PitchZoneKey,
  PitchZoneMetric,
  PivotMinutePoint,
  PlayerProfile,
  PlayerSwapRecommendation,
  PlayerWPAEntry,
  PostureKey,
  RibbonPoint,
  ScorelinePredictionSummary,
  ShotEvent,
  StatsBombSeasonEntry,
  SubstitutionImpactOption,
  TacticalPostureOption,
  TeamFinishingDiagnostic,
  TeamPresetEntry,
  TeamSeasonStatsInput,
  TeamSide,
  TeamStrengthConvertResponse,
  TrajectoryQueryResult,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import { formatMinuteDisplay } from "@/lib/probabilityFormatters";

// Fitted constants mirrored from backend/app/engine/calibrated_params.json by backend/scripts/sync_mirrors.py
// (fitted by backend/scripts/fit_and_backtest.py) — regenerate, do not edit by hand.
const EMPIRICAL_5M_SHARES: number[] = [
  0.03747, 0.0481, 0.04787, 0.05065, 0.04903, 0.0488, 0.05389, 0.04949, 0.07586, 0.05342, 0.05828, 0.06568, 0.05759, 0.05944, 0.0592, 0.0599, 0.06568, 0.05967,
];
const EMPIRICAL_5M_TOTAL = EMPIRICAL_5M_SHARES.reduce((a, b) => a + b, 0);
const STOPPAGE_2H_WEIGHT_PER_MIN = 0.01373;
const DEFAULT_ADDED_TIME = 4;
const EXTRA_TIME_FACTOR = 0.2936;
const CALIBRATED_RHO = -0.0759;
const CALIBRATED_KAPPA = 0.07;
const POSSESSION_COEF = -1.9215;
const GS_PARAMS = {
  lead1Early: -0.4452,
  lead1CounterLate: -0.5419,
  trail1Base: -0.0727,
  trail1Late: 0.0795,
  lead2Plus: -0.0414,
  trail2Plus: 0.2053,
};
const MOM_WEIGHTS = {
  wShots10m: 0.1687,
  wXg5mDecay: -0.7444,
  wXg15mDecay: 1.0565,
  wBoxShots15m: 0.7176,
  wFieldTilt15m: -0.1784,
};
const MOM_SCALES = {
  shots10m: 1.941,
  xg5mDecay: 0.1624,
  xg15mDecay: 0.2786,
  boxShots15m: 1.8026,
  fieldTilt15m: 0.1987,
};
const SHOT_PROXY: [number, number] = [0.1929, 0.0539];
const RED_CARD_BETA_SELF = 0.4251;
const RED_CARD_BETA_OPP = 0.5164;
const FATIGUE_ONSET_MIN = 0;
const FATIGUE_DECAY_PER_35M = 0.12;
const FATIGUE_FLOOR = 0.6657;
const POSTURE_MULTS: Partial<Record<PostureKey, [number, number]>> = {
  low_block: [0.9849, 0.9994],
  balanced: [1.0, 1.0],
  high_press: [1.0339, 1.0151],
};
const TIME_BUCKET_TEMPS: [number, number, number] = [0.9474, 0.9373, 0.9616];
const SHOT_XG_WEIGHTS = [-1.32703, -0.14044, 1.18294, 0.11393, -1.27145, 0.99437, -0.24614];
const PENALTY_CONVERSION = 0.751;
const SHOOTOUT_CONVERSION = 0.6441;
const SHOOTOUT_KEEPER_SAVE = 0.2542;
const GLOBAL_GOALS: [number, number] = [1.5, 1.1393];
const SEASON_K_TEAM = 12;

// Structural choices of the in-play model (backend/app/engine/inplay_model.py), not fitted numbers
const LATE_START_MINUTE = 65;
const LATE_SPAN_MINUTES = 25;
const XG_FAST_DECAY_MIN = 5;
// Pitch markings (Law 1; StatsBomb 120 x 80 yards; shot x / y are % of length / width)
const PENALTY_AREA_DEPTH_PCT = (18 / 120) * 100;
const GOAL_AREA_Y_PCT: [number, number] = [(30 / 80) * 100, (50 / 80) * 100];
const PITCH_LENGTH_M = 105.0;
const PITCH_WIDTH_M = 68.0;
const GOAL_WIDTH_M = 7.32;
const Z_95 = 1.959964;

const FACTORIALS: number[] = [1];
for (let k = 1; k <= 26; k++) FACTORIALS[k] = FACTORIALS[k - 1] * k;

const DEFAULT_STATS: LiveTacticalStats = {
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
};

const DEFAULT_KO: KnockoutConfig = {
  enabled: false,
  is_two_leg: false,
  first_leg_home_goals: 0,
  first_leg_away_goals: 0,
  home_penalty_skill: 0.5,
};

export function localComputeShotGeometryXg(
  xNorm: number,
  yNorm: number,
  team: TeamSide,
  opts?: {
    isHeader?: boolean;
    isSetPiece?: boolean;
    isPenalty?: boolean;
    underPressure?: boolean;
  }
): { xg: number; distanceM: number; angleDeg: number } {
  if (opts?.isPenalty) {
    const angleRad = 2 * Math.atan(GOAL_WIDTH_M / 2 / 11.0);
    return { xg: PENALTY_CONVERSION, distanceM: 11.0, angleDeg: Number(((angleRad * 180) / Math.PI).toFixed(1)) };
  }
  const xc = Math.max(0, Math.min(100, xNorm));
  const yc = Math.max(0, Math.min(100, yNorm));
  const distPctX = team === "home" ? 100 - xc : xc;
  const dxM = (distPctX / 100) * PITCH_LENGTH_M;
  const dyM = (Math.abs(yc - 50) / 100) * PITCH_WIDTH_M;
  const distanceM = Math.hypot(dxM, dyM);
  // visible angle between the posts (same geometry as backend shot_distance_angle)
  const denom = dxM * dxM + dyM * dyM - (GOAL_WIDTH_M / 2) * (GOAL_WIDTH_M / 2);
  const angleRad = Math.atan2(GOAL_WIDTH_M * dxM, denom);
  const feats = [
    1.0,
    distanceM,
    angleRad,
    distanceM * angleRad,
    opts?.isHeader ? 1.0 : 0.0,
    opts?.isSetPiece ? 1.0 : 0.0,
    opts?.underPressure ? 1.0 : 0.0,
  ];
  let z = 0;
  for (let i = 0; i < SHOT_XG_WEIGHTS.length; i++) z += SHOT_XG_WEIGHTS[i] * feats[i];
  const prob = z >= 0 ? 1.0 / (1.0 + Math.exp(-z)) : Math.exp(z) / (1.0 + Math.exp(z));
  return {
    xg: Number(prob.toFixed(4)),
    distanceM: Number(distanceM.toFixed(1)),
    angleDeg: Number(((angleRad * 180) / Math.PI).toFixed(1)),
  };
}

export function phiTimeLocal(minute: number, totalMinutes = 90, addedTime = 0): number {
  const regEnd = Math.max(1, totalMinutes);
  const extra = Math.max(0, addedTime);
  const fullEnd = regEnd + extra;
  if (minute >= fullEnd) return 0;
  if (minute <= 0) return 1;

  const scale = regEnd / 90;
  const totalWeight = 1 + STOPPAGE_2H_WEIGHT_PER_MIN * (extra / scale);
  let rem = 0;
  for (let idx = 0; idx < EMPIRICAL_5M_SHARES.length; idx++) {
    const start = idx * 5 * scale;
    const end = (idx + 1) * 5 * scale;
    if (minute < end) {
      const s = Math.max(minute, start);
      const share = EMPIRICAL_5M_SHARES[idx] / EMPIRICAL_5M_TOTAL;
      rem += share * ((end - s) / (end - start));
    }
  }
  if (extra > 0 && minute < fullEnd) {
    const s = Math.max(minute, regEnd);
    rem += STOPPAGE_2H_WEIGHT_PER_MIN * ((fullEnd - s) / scale);
  }
  return Math.max(0, Math.min(1, rem / totalWeight));
}

function getLocalTemperature(minute: number, totalMinutes = 90): number {
  const [t0, t1, t2] = TIME_BUCKET_TEMPS;
  const scale = Math.max(1, totalMinutes) / 90;
  const m = minute / scale;
  if (m <= 15) return t0;
  if (m <= 45) return t0 + ((m - 15) / 30) * (t1 - t0);
  if (m <= 75) return t1 + ((m - 45) / 30) * (t2 - t1);
  return t2;
}

function poissonPmf(k: number, lam: number): number {
  if (lam <= 1e-12) return k === 0 ? 1 : 0;
  return (Math.exp(-lam) * Math.pow(lam, k)) / FACTORIALS[k];
}

// Mirror of backend app/engine/bayesian_live_stats.compute_bayesian_lambda_multipliers + inplay_model.live_factor
export function computeLocalBayesianMultipliers(
  lambdaHomePre: number,
  lambdaAwayPre: number,
  minute: number,
  stats?: LiveTacticalStats,
  totalMinutes = 90,
  addedTime = 0
): { multH: number; multA: number; liveWeight: number } {
  if (!stats || (stats.home_xg <= 0 && stats.away_xg <= 0 && stats.home_shots <= 0 && stats.away_shots <= 0)) {
    return { multH: 1, multA: 1, liveWeight: 0 };
  }
  const elapsed = 1 - phiTimeLocal(minute, totalMinutes, addedTime);
  // measured xG when the feed has it, otherwise the fitted shot-count proxy
  const measured = stats.home_xg > 0 || stats.away_xg > 0;
  const xgH = measured
    ? stats.home_xg
    : SHOT_PROXY[0] * stats.home_sot + SHOT_PROXY[1] * Math.max(0, stats.home_shots - stats.home_sot);
  const xgA = measured
    ? stats.away_xg
    : SHOT_PROXY[0] * stats.away_sot + SHOT_PROXY[1] * Math.max(0, stats.away_shots - stats.away_sot);

  const diffs = [
    (stats.home_shots_10m ?? 0) - (stats.away_shots_10m ?? 0),
    (stats.home_xg_5m_decay ?? 0) - (stats.away_xg_5m_decay ?? 0),
    (stats.home_xg_15m_decay ?? 0) - (stats.away_xg_15m_decay ?? 0),
    (stats.home_box_shots_15m ?? 0) - (stats.away_box_shots_15m ?? 0),
    stats.home_field_tilt_15m !== undefined && stats.home_field_tilt_15m !== null ? stats.home_field_tilt_15m - 0.5 : 0,
  ];
  const weights = [
    MOM_WEIGHTS.wShots10m,
    MOM_WEIGHTS.wXg5mDecay,
    MOM_WEIGHTS.wXg15mDecay,
    MOM_WEIGHTS.wBoxShots15m,
    MOM_WEIGHTS.wFieldTilt15m,
  ];
  const scales = [
    MOM_SCALES.shots10m,
    MOM_SCALES.xg5mDecay,
    MOM_SCALES.xg15mDecay,
    MOM_SCALES.boxShots15m,
    MOM_SCALES.fieldTilt15m,
  ];
  let tilt = 0;
  for (let i = 0; i < diffs.length; i++) tilt += weights[i] * Math.tanh(diffs[i] / scales[i]);
  const logM = (POSSESSION_COEF * (stats.home_possession - 50)) / 100 + tilt;

  const k = CALIBRATED_KAPPA;
  const lh = Math.max(1e-6, lambdaHomePre);
  const la = Math.max(1e-6, lambdaAwayPre);
  const multH = (lh + k * xgH * Math.exp(logM)) / (1 + k * elapsed) / lh;
  const multA = (la + k * xgA * Math.exp(-logM)) / (1 + k * elapsed) / la;
  const w = (k * elapsed) / (1 + k * elapsed);
  return {
    multH: Number(multH.toFixed(4)),
    multA: Number(multA.toFixed(4)),
    liveWeight: Number(w.toFixed(4)),
  };
}

// Game-state factors (backend inplay_model.game_state_factors): exp(effect), late share 0 -> 1 from 65' to 90'
function gameStateFactors(diff: number, minute: number): [number, number] {
  if (diff === 0) return [1, 1];
  const lr = Math.max(0, Math.min(1, (minute - LATE_START_MINUTE) / LATE_SPAN_MINUTES));
  const lead1 = Math.exp(GS_PARAMS.lead1Early * (1 - lr) + GS_PARAMS.lead1CounterLate * lr);
  const trail1 = Math.exp(GS_PARAMS.trail1Base + GS_PARAMS.trail1Late * lr);
  const lead2 = Math.exp(GS_PARAMS.lead2Plus);
  const trail2 = Math.exp(GS_PARAMS.trail2Plus);
  if (diff === 1) return [lead1, trail1];
  if (diff === -1) return [trail1, lead1];
  if (diff >= 2) return [lead2, trail2];
  return [trail2, lead2];
}

// Final-score matrix from remaining-goal rates (backend remaining_goals_distribution + build_score_matrix_11x11)
function scoreMatrix11(lamH: number, lamA: number, gH: number, gA: number, rho: number, maxDelta = 22): number[][] {
  const matrix: number[][] = Array.from({ length: 11 }, () => Array(11).fill(0));
  for (let di = 0; di <= maxDelta; di++) {
    const pH = poissonPmf(di, lamH);
    for (let dj = 0; dj <= maxDelta; dj++) {
      let tau = 1.0;
      if (di === 0 && dj === 0) tau = Math.max(0, 1 - lamH * lamA * rho);
      else if (di === 0 && dj === 1) tau = Math.max(0, 1 + lamH * rho);
      else if (di === 1 && dj === 0) tau = Math.max(0, 1 + lamA * rho);
      else if (di === 1 && dj === 1) tau = Math.max(0, 1 - rho);
      matrix[Math.min(10, gH + di)][Math.min(10, gA + dj)] += pH * poissonPmf(dj, lamA) * tau;
    }
  }
  let tot = 0;
  for (let i = 0; i < 11; i++) for (let j = 0; j < 11; j++) tot += matrix[i][j];
  if (tot > 0) {
    for (let i = 0; i < 11; i++) for (let j = 0; j < 11; j++) matrix[i][j] /= tot;
  } else {
    matrix[Math.min(10, gH)][Math.min(10, gA)] = 1;
  }
  return matrix;
}

function matrix1x2(m: number[][]): { hw: number; d: number; aw: number } {
  let hw = 0;
  let d = 0;
  let aw = 0;
  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      if (i > j) hw += m[i][j];
      else if (i === j) d += m[i][j];
      else aw += m[i][j];
    }
  }
  return { hw, d, aw };
}

function buildFoldedGrid6x6(matrix11: number[][]): number[][] {
  const g: number[][] = Array.from({ length: 6 }, () => Array(6).fill(0));
  let tot = 0;
  for (let i = 0; i < 11; i++) {
    const ri = Math.min(5, i);
    for (let j = 0; j < 11; j++) {
      const cj = Math.min(5, j);
      g[ri][cj] += matrix11[i][j];
      tot += matrix11[i][j];
    }
  }
  if (tot > 0) {
    for (let r = 0; r < 6; r++) {
      for (let c = 0; c < 6; c++) {
        g[r][c] = Number((g[r][c] / tot).toFixed(6));
      }
    }
  }
  return g;
}

export function localTrQuery(params: {
  minute: number;
  lambdaHomePre: number;
  lambdaAwayPre: number;
  homeGoals: number;
  awayGoals: number;
  homeReds: number;
  awayReds: number;
  totalMinutes?: number;
  addedTime?: number;
  rho?: number;
  liveStats?: LiveTacticalStats;
}): TrajectoryQueryResult {
  const totalMinutes = params.totalMinutes ?? 90;
  const addedTime = params.addedTime ?? DEFAULT_ADDED_TIME;
  const rho0 = params.rho ?? CALIBRATED_RHO;
  const phi = phiTimeLocal(params.minute, totalMinutes, addedTime);
  const { multH, multA } = computeLocalBayesianMultipliers(
    params.lambdaHomePre,
    params.lambdaAwayPre,
    params.minute,
    params.liveStats,
    totalMinutes,
    addedTime
  );

  const gH = Math.max(0, Math.round(params.homeGoals));
  const gA = Math.max(0, Math.round(params.awayGoals));
  const rH = Math.max(0, Math.round(params.homeReds));
  const rA = Math.max(0, Math.round(params.awayReds));

  const [psiH, psiA] = gameStateFactors(gH - gA, params.minute);

  const gammaH = Math.exp(-RED_CARD_BETA_SELF * rH + RED_CARD_BETA_OPP * rA);
  const gammaA = Math.exp(-RED_CARD_BETA_SELF * rA + RED_CARD_BETA_OPP * rH);

  const lamH = params.lambdaHomePre * multH * phi * gammaH * psiH;
  const lamA = params.lambdaAwayPre * multA * phi * gammaA * psiA;
  const rho = rho0 * phi;

  const matrix: number[][] = Array.from({ length: 11 }, () => Array(11).fill(0));
  for (let di = 0; di <= 22; di++) {
    const pH = poissonPmf(di, lamH);
    for (let dj = 0; dj <= 22; dj++) {
      let tau = 1.0;
      if (lamH > 1e-12 || lamA > 1e-12) {
        if (di === 0 && dj === 0) tau = Math.max(0, 1 - lamH * lamA * rho);
        else if (di === 0 && dj === 1) tau = Math.max(0, 1 + lamH * rho);
        else if (di === 1 && dj === 0) tau = Math.max(0, 1 + lamA * rho);
        else if (di === 1 && dj === 1) tau = Math.max(0, 1 - rho);
      }
      const p = pH * poissonPmf(dj, lamA) * tau;
      const i = Math.min(10, gH + di);
      const j = Math.min(10, gA + dj);
      matrix[i][j] += p;
    }
  }

  for (let i = 0; i < Math.min(11, gH); i++) {
    for (let j = 0; j < 11; j++) matrix[i][j] = 0;
  }
  for (let j = 0; j < Math.min(11, gA); j++) {
    for (let i = 0; i < 11; i++) matrix[i][j] = 0;
  }

  let normSum = 0;
  let nzCount = 0;
  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      if (matrix[i][j] > 0) {
        normSum += matrix[i][j];
        nzCount += 1;
      }
    }
  }

  // Smooth time-bucketed Temperature Scaling directly on feasible 11x11 cells
  const tempT = getLocalTemperature(params.minute, totalMinutes);
  if (normSum > 0 && nzCount > 1 && Math.abs(tempT - 1.0) >= 1e-4) {
    let tSum = 0;
    for (let i = 0; i < 11; i++) {
      for (let j = 0; j < 11; j++) {
        if (matrix[i][j] > 0) {
          const pNorm = matrix[i][j] / normSum;
          const pScaled = Math.pow(pNorm, 1 / tempT);
          matrix[i][j] = pScaled;
          tSum += pScaled;
        }
      }
    }
    normSum = tSum;
  }

  let homeWin = 0;
  let draw = 0;
  let awayWin = 0;
  const cells: ExactScoreProbability[] = [];

  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      const val =
        normSum > 0
          ? matrix[i][j] / normSum
          : i === Math.min(10, gH) && j === Math.min(10, gA)
          ? 1
          : 0;
      matrix[i][j] = Number(val.toFixed(6));
      if (i > j) homeWin += val;
      else if (i === j) draw += val;
      else awayWin += val;
      cells.push({
        score: `${i === 10 ? "10+" : i}-${j === 10 ? "10+" : j}`,
        home_goals: i,
        away_goals: j,
        probability: Number(val.toFixed(6)),
      });
    }
  }

  cells.sort((a, b) => b.probability - a.probability);
  const top5 = cells.slice(0, 5);
  const hw = Number(homeWin.toFixed(6));
  const dr = Number(draw.toFixed(6));
  const aw = Number(Math.max(0, 1 - hw - dr).toFixed(6));

  const elXgH =
    params.liveStats && (params.liveStats.home_xg > 0 || params.minute > 0)
      ? params.liveStats.home_xg
      : (1 - phi) * params.lambdaHomePre;
  const elXgA =
    params.liveStats && (params.liveStats.away_xg > 0 || params.minute > 0)
      ? params.liveStats.away_xg
      : (1 - phi) * params.lambdaAwayPre;

  const scoreline_prediction: ScorelinePredictionSummary = {
    most_likely_score: top5[0] ?? { score: `${gH}-${gA}`, home_goals: gH, away_goals: gA, probability: 1 },
    top_5_scores: top5,
    projected_final_goals: {
      home: Number((gH + lamH).toFixed(2)),
      away: Number((gA + lamA).toFixed(2)),
    },
    projected_final_xg: {
      home: Number((elXgH + lamH).toFixed(2)),
      away: Number((elXgA + lamA).toFixed(2)),
    },
    score_grid_6x6: buildFoldedGrid6x6(matrix),
    grid_labels: ["0", "1", "2", "3", "4", "5+"],
  };

  return {
    minute: Number(params.minute.toFixed(2)),
    added_time: addedTime,
    phi_time: Number(phi.toFixed(6)),
    bayesian_multiplier_home: multH,
    bayesian_multiplier_away: multA,
    state: { home_goals: gH, away_goals: gA, home_reds: rH, away_reds: rA },
    remaining_xg: { home: Number(lamH.toFixed(4)), away: Number(lamA.toFixed(4)) },
    probabilities: { home_win: hw, draw: dr, away_win: aw },
    score_matrix_11x11: matrix,
    top_exact_scores: top5,
    scoreline_prediction,
  };
}

// Mirror of backend app/engine/strength_model.compute_lambdas_from_season_stats (fitted in-season model)
export function localConvertSeasonStats(
  homeStats: TeamSeasonStatsInput,
  awayStats: TeamSeasonStatsInput
): TeamStrengthConvertResponse {
  const [baseH, baseA] = GLOBAL_GOALS;
  const m = 0.5 * (baseH + baseA);
  const k = SEASON_K_TEAM;
  const rates = (st: TeamSeasonStatsInput) => {
    const n = Math.max(0, st.matches_played);
    const gf = st.goals_for ?? n * m;
    const ga = st.goals_against ?? n * m;
    return { att: (gf + k * m) / (n + k) / m, def: (ga + k * m) / (n + k) / m };
  };
  const h = rates(homeStats);
  const a = rates(awayStats);
  const lamH = Number((baseH * h.att * a.def).toFixed(2));
  const lamA = Number((baseA * a.att * h.def).toFixed(2));
  const ko = localTrQuery({
    minute: 0,
    lambdaHomePre: lamH,
    lambdaAwayPre: lamA,
    homeGoals: 0,
    awayGoals: 0,
    homeReds: 0,
    awayReds: 0,
    addedTime: 0,
  });
  const best = ko.top_exact_scores[0] ?? null;
  return {
    lambda_home_pre: lamH,
    lambda_away_pre: lamA,
    kickoff_probabilities: ko.probabilities,
    most_likely_score: best,
    top_scores: ko.top_exact_scores.slice(0, 3),
    rating_summary_vi: `Mô hình mùa giải đã hiệu chỉnh (co về trung bình ${k} trận): λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)}).`,
    rating_summary_en: `Fitted season model (shrunk by ${k} average matches): λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)}).`,
  };
}

export function buildLocalGoalThreat(
  match: MatchSummary,
  query: TrajectoryQueryResult
): GoalThreatOutlook {
  const lh = query.remaining_xg.home;
  const la = query.remaining_xg.away;
  const lamTot = lh + la;
  const pNoMore = Math.exp(-lamTot);
  const pNextH = lamTot > 1e-6 ? (1 - pNoMore) * (lh / lamTot) : 0;
  const pNextA = lamTot > 1e-6 ? (1 - pNoMore) * (la / lamTot) : 0;

  const phiNow = phiTimeLocal(query.minute, match.total_minutes, match.added_time);
  const winFrac = (dm: number) => {
    if (phiNow <= 1e-6) return 0;
    const phiNext = phiTimeLocal(query.minute + dm, match.total_minutes, match.added_time);
    return Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow));
  };
  const f5 = winFrac(5);
  const f10 = winFrac(10);
  const f15 = winFrac(15);

  const mat = query.score_matrix_11x11;
  let hCs = 0;
  let aCs = 0;
  for (let i = 0; i < 11; i++) {
    hCs += mat[i][0];
    aCs += mat[0][i];
  }
  return {
    next_5m: Number((1 - Math.exp(-lamTot * f5)).toFixed(4)),
    next_10m: Number((1 - Math.exp(-lamTot * f10)).toFixed(4)),
    next_15m: Number((1 - Math.exp(-lamTot * f15)).toFixed(4)),
    home_concede_10m: Number((1 - Math.exp(-la * f10)).toFixed(4)),
    away_concede_10m: Number((1 - Math.exp(-lh * f10)).toFixed(4)),
    next_goal_home: Number(pNextH.toFixed(4)),
    next_goal_away: Number(pNextA.toFixed(4)),
    no_more_goals: Number(pNoMore.toFixed(4)),
    home_clean_sheet: query.state.away_goals === 0 ? Number(hCs.toFixed(4)) : 0,
    away_clean_sheet: query.state.home_goals === 0 ? Number(aCs.toFixed(4)) : 0,
  };
}

function classifyZone(sh: ShotEvent): PitchZoneKey {
  const distX = sh.team === "home" ? 100 - sh.x : sh.x;
  if (distX > PENALTY_AREA_DEPTH_PCT) return "long_range";
  const [lo, hi] = GOAL_AREA_Y_PCT;
  if (sh.y >= lo && sh.y <= hi) return "central_box";
  if (sh.team === "home") return sh.y < lo ? "left_channel" : "right_channel";
  return sh.y < lo ? "right_channel" : "left_channel";
}

function buildLocalZonesAndFinishing(
  shots: ShotEvent[],
  stats: LiveTacticalStats,
  st: MatchStateSnapshot
): {
  pitch_zones: PitchZoneMetric[];
  home_finishing: TeamFinishingDiagnostic;
  away_finishing: TeamFinishingDiagnostic;
} {
  const meta: [PitchZoneKey, string, string][] = [
    ["central_box", "Khu Vực Trung Lộ (Vòng Cấm)", "Central Danger Box"],
    ["left_channel", "Hành Lang Trái / Nách Trái", "Left Channel & Half-Space"],
    ["right_channel", "Hành Lang Phải / Nách Phải", "Right Channel & Half-Space"],
    ["long_range", "Sút Xa Ngoài Vòng Cấm", "Long Range (Outside Box)"],
  ];
  const map: Record<PitchZoneKey, { hs: number; as: number; hxg: number; axg: number }> = {
    central_box: { hs: 0, as: 0, hxg: 0, axg: 0 },
    left_channel: { hs: 0, as: 0, hxg: 0, axg: 0 },
    right_channel: { hs: 0, as: 0, hxg: 0, axg: 0 },
    long_range: { hs: 0, as: 0, hxg: 0, axg: 0 },
  };
  for (const sh of shots) {
    const z = classifyZone(sh);
    if (sh.team === "home") {
      map[z].hs += 1;
      map[z].hxg += sh.xg;
    } else {
      map[z].as += 1;
      map[z].axg += sh.xg;
    }
  }
  const totH = Object.values(map).reduce((a, b) => a + b.hxg, 0);
  const totA = Object.values(map).reduce((a, b) => a + b.axg, 0);
  const pitch_zones: PitchZoneMetric[] = meta.map(([zone, label_vi, label_en]) => ({
    zone,
    label_vi,
    label_en,
    home_shots: map[zone].hs,
    away_shots: map[zone].as,
    home_xg: Number(map[zone].hxg.toFixed(2)),
    away_xg: Number(map[zone].axg.toFixed(2)),
    home_share_pct: totH > 1e-6 ? Number(((map[zone].hxg / totH) * 100).toFixed(1)) : 0,
    away_share_pct: totA > 1e-6 ? Number(((map[zone].axg / totA) * 100).toFixed(1)) : 0,
  }));

  const buildDiag = (side: TeamSide): TeamFinishingDiagnostic => {
    const isH = side === "home";
    const goals = isH ? st.home_goals : st.away_goals;
    const xg = isH ? stats.home_xg : stats.away_xg;
    const shCnt = isH ? stats.home_shots : stats.away_shots;
    const delta = Number((goals - xg).toFixed(2));
    // sampling SD of goals given the shots taken; outside the 95% band = finishing beyond chance
    const sideXg = shots.filter((s) => s.team === side).map((s) => s.xg);
    const sd = sideXg.length > 0 ? Math.sqrt(sideXg.reduce((acc, q) => acc + q * (1 - q), 0)) : Math.sqrt(Math.max(0, xg));
    const clinical = sd > 0 && delta >= Z_95 * sd;
    const wasteful = sd > 0 && delta <= -Z_95 * sd;
    const topZ = [...pitch_zones].sort((a, b) => (isH ? b.home_xg - a.home_xg : b.away_xg - a.away_xg))[0];
    return {
      team: side,
      goals,
      xg: Number(xg.toFixed(2)),
      finishing_delta: delta,
      shots: shCnt,
      sot: isH ? stats.home_sot : stats.away_sot,
      xg_per_shot: shCnt > 0 ? Number((xg / shCnt).toFixed(2)) : 0,
      primary_zone_vi: topZ.label_vi,
      primary_zone_en: topZ.label_en,
      verdict_vi: clinical
        ? `Dứt điểm cực sắc bén (+${delta.toFixed(2)} bàn so với xG)`
        : wasteful
        ? `Phung phí cơ hội (${delta.toFixed(2)} bàn so với xG)`
        : "Hiệu suất dứt điểm trong biên dao động ngẫu nhiên của xG (95%)",
      verdict_en: clinical
        ? `Clinical finishing (+${delta.toFixed(2)} goals above xG)`
        : wasteful
        ? `Wasteful finishing (${delta.toFixed(2)} goals vs xG)`
        : "Finishing within normal xG variance (95% band)",
    };
  };

  return { pitch_zones, home_finishing: buildDiag("home"), away_finishing: buildDiag("away") };
}

// Shoot-out with no squads (backend penalty_shootout fallback): both sides kick at the fitted shoot-out rate
function localShootout(match: MatchSummary): PenaltyShootoutDetail {
  const pmf: number[] = [1];
  for (let k = 0; k < 5; k++) {
    const next = Array(pmf.length + 1).fill(0);
    for (let i = 0; i < pmf.length; i++) {
      next[i] += pmf[i] * (1 - SHOOTOUT_CONVERSION);
      next[i + 1] += pmf[i] * SHOOTOUT_CONVERSION;
    }
    pmf.splice(0, pmf.length, ...next);
  }
  const pH = match.knockout.home_penalty_skill;
  return {
    home_shootout_win_prob: Number(pH.toFixed(5)),
    away_shootout_win_prob: Number((1 - pH).toFixed(5)),
    sudden_death_prob: Number(pmf.reduce((acc, p) => acc + p * p, 0).toFixed(5)),
    home_gk_name: `${match.home_short} GK`,
    away_gk_name: `${match.away_short} GK`,
    home_gk_save_pct: SHOOTOUT_KEEPER_SAVE,
    away_gk_save_pct: SHOOTOUT_KEEPER_SAVE,
    home_takers: [],
    away_takers: [],
    source: "prior_skill_fallback",
  };
}

// Mirror of backend app/engine/knockout_engine.evaluate_knockout_qualification
function localKnockout(
  match: MatchSummary,
  q: TrajectoryQueryResult,
  lamHPre: number,
  lamAPre: number
): KnockoutQualificationResult {
  const ko = match.knockout;
  const flH = ko.is_two_leg ? ko.first_leg_home_goals : 0;
  const flA = ko.is_two_leg ? ko.first_leg_away_goals : 0;
  const base = {
    is_two_leg: ko.is_two_leg,
    aggregate_home: q.state.home_goals + flH,
    aggregate_away: q.state.away_goals + flA,
    first_leg_home_goals: flH,
    first_leg_away_goals: flA,
  };
  if (!ko.enabled) {
    // not a knockout tie: "qualify" just splits the draw evenly (no tie-break is played)
    return {
      ...base,
      enabled: false,
      home_qualify_prob: q.probabilities.home_win + 0.5 * q.probabilities.draw,
      away_qualify_prob: q.probabilities.away_win + 0.5 * q.probabilities.draw,
      extra_time_prob: 0,
      penalties_prob: 0,
      home_qualify_90: 0,
      away_qualify_90: 0,
      home_qualify_et: 0,
      away_qualify_et: 0,
      home_qualify_pens: 0,
      away_qualify_pens: 0,
      shootout_detail: null,
    };
  }
  const mat = q.score_matrix_11x11;
  let home90 = 0;
  let tie90 = 0;
  let away90 = 0;
  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      const dAgg = i + flH - (j + flA);
      if (dAgg > 0) home90 += mat[i][j];
      else if (dAgg === 0) tie90 += mat[i][j];
      else away90 += mat[i][j];
    }
  }
  // a 120-minute trajectory already covers extra time (see knockout_engine.py); a 90-minute one, stoppage included, does not
  const alreadyInEt = match.total_minutes >= 120;
  let homeEt = 0;
  let awayEt = 0;
  let pens = tie90;
  if (!alreadyInEt) {
    const gammaH = Math.exp(-RED_CARD_BETA_SELF * q.state.home_reds + RED_CARD_BETA_OPP * q.state.away_reds);
    const gammaA = Math.exp(-RED_CARD_BETA_SELF * q.state.away_reds + RED_CARD_BETA_OPP * q.state.home_reds);
    const etH = lamHPre * EXTRA_TIME_FACTOR * gammaH * q.bayesian_multiplier_home;
    const etA = lamAPre * EXTRA_TIME_FACTOR * gammaA * q.bayesian_multiplier_away;
    const et = matrix1x2(scoreMatrix11(etH, etA, 0, 0, CALIBRATED_RHO * EXTRA_TIME_FACTOR, 12));
    homeEt = tie90 * et.hw;
    awayEt = tie90 * et.aw;
    pens = tie90 * et.d;
  }
  const so = localShootout(match);
  const homePens = pens * so.home_shootout_win_prob;
  const awayPens = pens * (1 - so.home_shootout_win_prob);
  const totalHome = home90 + homeEt + homePens;
  return {
    ...base,
    enabled: true,
    home_qualify_prob: Number(totalHome.toFixed(6)),
    away_qualify_prob: Number(Math.max(0, 1 - totalHome).toFixed(6)),
    extra_time_prob: Number((alreadyInEt ? 0 : tie90).toFixed(6)),
    penalties_prob: Number(pens.toFixed(6)),
    home_qualify_90: Number(home90.toFixed(6)),
    away_qualify_90: Number(away90.toFixed(6)),
    home_qualify_et: Number(homeEt.toFixed(6)),
    away_qualify_et: Number(awayEt.toFixed(6)),
    home_qualify_pens: Number(homePens.toFixed(6)),
    away_qualify_pens: Number(awayPens.toFixed(6)),
    shootout_detail: so,
  };
}

// Mirror of backend live_feed_ingestor._compute_radar
function localRadar(
  summary: Pick<MatchSummary, "lambda_home_pre" | "lambda_away_pre" | "total_minutes" | "added_time" | "home_short" | "away_short" | "knockout" | "current_minute">,
  q: TrajectoryQueryResult
): MatchSummary["radar"] {
  const pre = localTrQuery({
    minute: 0,
    lambdaHomePre: summary.lambda_home_pre,
    lambdaAwayPre: summary.lambda_away_pre,
    homeGoals: 0,
    awayGoals: 0,
    homeReds: 0,
    awayReds: 0,
    totalMinutes: summary.total_minutes,
    addedTime: summary.added_time,
  });
  const favHome = pre.probabilities.home_win >= pre.probabilities.away_win;
  const favPre = favHome ? pre.probabilities.home_win : pre.probabilities.away_win;
  const favNow = favHome ? q.probabilities.home_win : q.probabilities.away_win;
  const dogNow = favHome ? q.probabilities.away_win : q.probabilities.home_win;
  const upset = favPre > 0 ? Number(((100 * Math.max(0, favPre - favNow)) / favPre).toFixed(1)) : 0;
  const lamTot = q.remaining_xg.home + q.remaining_xg.away;
  const phiNow = phiTimeLocal(q.minute, summary.total_minutes, summary.added_time);
  const phiNext = phiTimeLocal(q.minute + 10, summary.total_minutes, summary.added_time);
  const frac = phiNow > 1e-9 ? Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow)) : 0;
  const tension = 1 - Math.exp(-lamTot * frac);
  const matchLen = summary.total_minutes + summary.added_time;
  const avg10 = 1 - Math.exp((-(summary.lambda_home_pre + summary.lambda_away_pre) * 10) / matchLen);
  const surgeHome = q.bayesian_multiplier_home >= q.bayesian_multiplier_away;
  const surge = Number((surgeHome ? q.bayesian_multiplier_home : q.bayesian_multiplier_away).toFixed(2));
  const tags: string[] = [];
  if (summary.knockout.enabled) tags.push(summary.knockout.is_two_leg ? "knockout_2leg" : "knockout");
  if (dogNow > favNow) tags.push("upset_alert");
  if (tension > avg10 && summary.current_minute < summary.total_minutes + summary.added_time) tags.push("goal_tension");
  if (surge > 1 && surgeHome !== favHome) tags.push("tactical_surge");
  if (q.state.home_reds > 0 || q.state.away_reds > 0) tags.push("red_card_chaos");
  return {
    upset_score: upset,
    late_goal_tension_10m: Number(tension.toFixed(4)),
    tactical_surge_mult: surge,
    tactical_surge_team: surgeHome ? summary.home_short : summary.away_short,
    tags,
  };
}

export function buildLocalAnalytics(
  match: MatchSummary,
  markers: EventTimelineMarker[],
  queryOverride?: TrajectoryQueryResult,
  shots: ShotEvent[] = []
): MatchAnalyticsResponse {
  const seedShots = (shots.length > 0 ? shots : OFFLINE_MATCH_SEEDS[match.match_id]?.shots ?? []).filter(
    (s) => s.minute <= match.current_minute + 0.5
  );
  const q =
    queryOverride ??
    localTrQuery({
      minute: match.current_minute,
      lambdaHomePre: match.lambda_home_pre,
      lambdaAwayPre: match.lambda_away_pre,
      homeGoals: match.state.home_goals,
      awayGoals: match.state.away_goals,
      homeReds: match.state.home_reds,
      awayReds: match.state.away_reds,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
  const { multH, multA, liveWeight } = computeLocalBayesianMultipliers(
    match.lambda_home_pre,
    match.lambda_away_pre,
    match.current_minute,
    match.live_stats,
    match.total_minutes,
    match.added_time
  );

  // Momentum chart (backend build_attack_momentum_wave): 100 * tanh(net decayed xG / its spread on training minutes)
  const wave: MomentumBarPoint[] = [];
  const endM = Math.max(1, Math.round(match.current_minute));
  const netByMin: number[] = Array(endM + 1).fill(0);
  for (const sh of seedShots) {
    const mm = Math.max(1, Math.min(endM, Math.ceil(sh.minute)));
    netByMin[mm] += sh.team === "home" ? sh.xg : -sh.xg;
  }
  let carry = 0;
  const step = Math.exp(-1 / XG_FAST_DECAY_MIN);
  for (let m = 1; m <= endM; m++) {
    carry = carry * step + netByMin[m];
    wave.push({ minute: m, pressure: Number((100 * Math.tanh(carry / MOM_SCALES.xg5mDecay)).toFixed(1)) });
  }

  // Win-probability added: the swing of each goal / red card; shots and xG from the logged shots
  const agg = new Map<string, PlayerWPAEntry & { peakAbs: number }>();
  const entryFor = (player: string, team: TeamSide) => {
    const name = player.trim() || (team === "home" ? match.home_short : match.away_short);
    const key = `${team}|${name}`;
    let e = agg.get(key);
    if (!e) {
      e = { player: name, team, goals: 0, red_cards: 0, shots: 0, xg: 0, total_wpa: 0, peak_moment_minute: null, peak_moment_vi: "", peak_moment_en: "", peakAbs: -1 };
      agg.set(key, e);
    }
    return e;
  };
  for (const mk of markers) {
    const e = entryFor(mk.event.player, mk.event.team);
    if (mk.event.type === "goal") e.goals += 1;
    else e.red_cards += 1;
    const sw = mk.event.team === "home" ? mk.home_win_swing : mk.away_win_swing;
    e.total_wpa += sw;
    if (Math.abs(sw) > e.peakAbs) {
      e.peakAbs = Math.abs(sw);
      e.peak_moment_minute = mk.event.minute;
      e.peak_moment_vi = mk.summary_vi;
      e.peak_moment_en = mk.summary_en;
    }
  }
  for (const sh of seedShots) {
    const e = entryFor(sh.player, sh.team);
    e.shots += 1;
    e.xg += sh.xg;
  }
  const board: PlayerWPAEntry[] = [...agg.values()]
    .map(({ peakAbs: _peak, ...rest }) => ({ ...rest, xg: Number(rest.xg.toFixed(2)), total_wpa: Number(rest.total_wpa.toFixed(4)) }))
    .sort((a, b) => b.total_wpa - a.total_wpa);

  // No line-up offline: no player-level features (the shoot-out uses the fitted average kick)
  const roster: PlayerProfile[] = [];
  const ko = localKnockout(match, q, match.lambda_home_pre, match.lambda_away_pre);

  const dh = (multH - 1) * 100;
  const da = (multA - 1) * 100;
  const sigVi =
    liveWeight === 0
      ? "Chưa có số liệu trực tiếp — mô hình giữ nguyên cường độ trước trận."
      : `Cập nhật theo số liệu trực tiếp: ${match.home_team} ${dh >= 0 ? "+" : ""}${dh.toFixed(1)}%, ${match.away_team} ${da >= 0 ? "+" : ""}${da.toFixed(1)}% (trọng số ${(liveWeight * 100).toFixed(0)}%).`;
  const sigEn =
    liveWeight === 0
      ? "No live statistics yet — the pre-match scoring rates are unchanged."
      : `Live update: ${match.home_team} ${dh >= 0 ? "+" : ""}${dh.toFixed(1)}%, ${match.away_team} ${da >= 0 ? "+" : ""}${da.toFixed(1)}% (${(liveWeight * 100).toFixed(0)}% live weight).`;

  const goal_threat = buildLocalGoalThreat(match, q);
  const { pitch_zones, home_finishing, away_finishing } = buildLocalZonesAndFinishing(
    seedShots,
    match.live_stats,
    q.state
  );

  return {
    match_id: match.match_id,
    minute: match.current_minute,
    live_stats: match.live_stats,
    bayesian: {
      lambda_home_prior: match.lambda_home_pre,
      lambda_away_prior: match.lambda_away_pre,
      lambda_home_posterior: Number((match.lambda_home_pre * multH).toFixed(3)),
      lambda_away_posterior: Number((match.lambda_away_pre * multA).toFixed(3)),
      multiplier_home: multH,
      multiplier_away: multA,
      live_weight: liveWeight,
      signal_summary_vi: sigVi,
      signal_summary_en: sigEn,
    },
    goal_threat,
    momentum_wave: wave,
    shots: seedShots,
    pitch_zones,
    home_finishing,
    away_finishing,
    wpa_leaderboard: board,
    mvp: board[0] ?? null,
    knockout: ko,
    roster,
  };
}

export function buildLocalCoachLab(
  match: MatchSummary,
  query: TrajectoryQueryResult,
  focusSide: TeamSide = "home"
): CoachDecisionLabResponse {
  // Mirror of backend app/engine/tactical_coach.evaluate_coach_decision_lab (no line-up offline -> no swaps)
  const focusTeam = focusSide === "home" ? match.home_team : match.away_team;
  const oppTeam = focusSide === "home" ? match.away_team : match.home_team;
  const ko = match.knockout;

  const evalAt = (qBase: TrajectoryQueryResult, attM: number, defM: number) => {
    const lh = qBase.remaining_xg.home * (focusSide === "home" ? attM : defM);
    const la = qBase.remaining_xg.away * (focusSide === "home" ? defM : attM);
    const st = qBase.state;
    const mat = scoreMatrix11(lh, la, st.home_goals, st.away_goals, CALIBRATED_RHO * qBase.phi_time);
    const p = matrix1x2(mat);
    const phiNow = phiTimeLocal(qBase.minute, match.total_minutes, match.added_time);
    const phiNext = phiTimeLocal(Math.min(match.total_minutes + match.added_time, qBase.minute + 10), match.total_minutes, match.added_time);
    const frac = phiNow > 1e-9 ? Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow)) : 0;
    const p10H = 1 - Math.exp(-lh * frac);
    const p10A = 1 - Math.exp(-la * frac);
    let cs = 0;
    if (focusSide === "home" && st.away_goals === 0) for (let i = 0; i < 11; i++) cs += mat[i][0];
    if (focusSide === "away" && st.home_goals === 0) for (let j = 0; j < 11; j++) cs += mat[0][j];
    const winP = focusSide === "home" ? p.hw : p.aw;
    const lossP = focusSide === "home" ? p.aw : p.hw;
    let qualP: number | null = null;
    if (ko.enabled) {
      const sim: TrajectoryQueryResult = {
        ...qBase,
        remaining_xg: { home: lh, away: la },
        probabilities: { home_win: p.hw, draw: p.d, away_win: p.aw },
        score_matrix_11x11: mat,
      };
      const res = localKnockout(
        match,
        sim,
        match.lambda_home_pre * (focusSide === "home" ? attM : defM),
        match.lambda_away_pre * (focusSide === "home" ? defM : attM)
      );
      qualP = focusSide === "home" ? res.home_qualify_prob : res.away_qualify_prob;
    }
    return { winP, drawP: p.d, lossP, csP: cs, c10: focusSide === "home" ? p10A : p10H, qualP };
  };
  const objective = (r: { winP: number; drawP: number; qualP: number | null }) =>
    ko.enabled && r.qualP !== null ? r.qualP : (3 * r.winP + r.drawP) / 3;

  const base = evalAt(query, 1, 1);
  const labels: [PostureKey, string, string, string][] = [
    ["low_block", "Khối Thấp Bảo Toàn", "Low Block (5-Back Lock)", "5-4-1 / 3-5-2"],
    ["balanced", "Cân Bằng Khối Trung Bình", "Balanced Mid-Block", "4-3-3"],
    ["high_press", "Pressing Tầm Cao", "High Press & Counter-Press", "4-2-3-1"],
  ];
  const specs: [PostureKey, string, string, string, number, number][] = labels.flatMap(([k, vi, en, hint]) => {
    const m = POSTURE_MULTS[k];
    return m ? [[k, vi, en, hint, m[0], m[1]] as [PostureKey, string, string, string, number, number]] : [];
  });

  let bestScore = -1;
  let bestPosture: PostureKey = "balanced";
  const postures: TacticalPostureOption[] = specs.map(([posture, label_vi, label_en, formation_hint, att, def]) => {
    const r = evalAt(query, att, def);
    const score = objective(r);
    if (score > bestScore + 1e-6) {
      bestScore = score;
      bestPosture = posture;
    }
    return {
      posture,
      label_vi,
      label_en,
      formation_hint,
      attack_mult: att,
      defense_mult: def,
      win_prob: Number(r.winP.toFixed(4)),
      draw_prob: Number(r.drawP.toFixed(4)),
      loss_prob: Number(r.lossP.toFixed(4)),
      win_delta: Number((r.winP - base.winP).toFixed(4)),
      not_lose_delta: Number((r.winP + r.drawP - (base.winP + base.drawP)).toFixed(4)),
      clean_sheet_prob: Number(r.csP.toFixed(4)),
      concede_10m_prob: Number(r.c10.toFixed(4)),
      qualify_prob: r.qualP !== null ? Number(r.qualP.toFixed(4)) : null,
      qualify_delta: r.qualP !== null && base.qualP !== null ? Number((r.qualP - base.qualP).toFixed(4)) : null,
      is_recommended: false,
      rationale_vi: `Nguy cơ thủng lưới 10' tới: ${(r.c10 * 100).toFixed(1)}% · Giữ sạch lưới ${(r.csP * 100).toFixed(1)}%.`,
      rationale_en: `Next-10' conceding risk: ${(r.c10 * 100).toFixed(1)}% · Clean sheet ${(r.csP * 100).toFixed(1)}%.`,
    };
  });
  postures.forEach((p) => {
    p.is_recommended = p.posture === bestPosture;
  });
  const rec = postures.find((p) => p.is_recommended) ?? postures[0];

  // Pivot curve: re-query the engine at each 5' checkpoint with the current score
  const lb = POSTURE_MULTS.low_block ?? [1, 1];
  const hp = POSTURE_MULTS.high_press ?? [1, 1];
  const curM = Math.floor(query.minute);
  const fullEnd = match.total_minutes + match.added_time;
  const cps = new Set<number>([Math.min(fullEnd, Math.max(1, curM))]);
  for (let m = Math.max(5, curM); m <= Math.min(fullEnd, 90); m += 5) cps.add(m);
  const pivot_curve: PivotMinutePoint[] = [];
  let lockdown: number | null = null;
  for (const m of [...cps].sort((a, b) => a - b)) {
    const qPt = localTrQuery({
      minute: m,
      lambdaHomePre: match.lambda_home_pre,
      lambdaAwayPre: match.lambda_away_pre,
      homeGoals: query.state.home_goals,
      awayGoals: query.state.away_goals,
      homeReds: query.state.home_reds,
      awayReds: query.state.away_reds,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
    const rLb = evalAt(qPt, lb[0], lb[1]);
    const rBal = evalAt(qPt, 1, 1);
    const rHp = evalAt(qPt, hp[0], hp[1]);
    const scores: Record<PostureKey, number> = {
      low_block: objective(rLb),
      balanced: objective(rBal),
      high_press: objective(rHp),
    };
    const opt = (Object.keys(scores) as PostureKey[]).reduce((a, b) => (scores[b] > scores[a] ? b : a));
    if (opt === "low_block" && lockdown === null) lockdown = m;
    const shown = (r: { winP: number; qualP: number | null }) => Number((ko.enabled && r.qualP !== null ? r.qualP : r.winP).toFixed(4));
    pivot_curve.push({ minute: m, low_block_win: shown(rLb), balanced_win: shown(rBal), high_press_win: shown(rHp), optimal_posture: opt });
  }

  const headVi =
    ko.enabled && rec.qualify_prob != null
      ? `Khuyến nghị cho HLV ${focusTeam}: ${rec.label_vi} (${rec.formation_hint}) → xác suất đi tiếp ${(rec.qualify_prob * 100).toFixed(1)}%.`
      : `Khuyến nghị cho HLV ${focusTeam}: ${rec.label_vi} (${rec.formation_hint}) — Xác suất thắng ${(rec.win_prob * 100).toFixed(1)}%.`;
  const headEn =
    ko.enabled && rec.qualify_prob != null
      ? `Coach call for ${focusTeam}: ${rec.label_en} (${rec.formation_hint}) → ${(rec.qualify_prob * 100).toFixed(1)}% to qualify.`
      : `Coach call for ${focusTeam}: ${rec.label_en} (${rec.formation_hint}) — ${(rec.win_prob * 100).toFixed(1)}% win.`;

  return {
    match_id: match.match_id,
    minute: query.minute,
    focus_side: focusSide,
    focus_team: focusTeam,
    opponent_team: oppTeam,
    baseline_win_prob: Number(base.winP.toFixed(4)),
    baseline_draw_prob: Number(base.drawP.toFixed(4)),
    baseline_loss_prob: Number(base.lossP.toFixed(4)),
    baseline_qualify_prob: base.qualP !== null ? Number(base.qualP.toFixed(4)) : null,
    recommended_posture: bestPosture,
    headline_call_vi: headVi,
    headline_call_en: headEn,
    optimal_lockdown_minute: lockdown,
    posture_source: "statsbomb_calibrated",
    postures,
    substitutions: [] as SubstitutionImpactOption[],
    player_swaps: [] as PlayerSwapRecommendation[],
    on_pitch_roster: [] as PlayerProfile[],
    bench_roster: [] as PlayerProfile[],
    pivot_curve,
  };
}

export function buildLocalBroadcastDesk(fullState: MatchFullStateResponse): BroadcastCasterDeskResponse {
  const { match, current_query, markers } = fullState;
  const st = current_query.state;
  const qH = localTrQuery({
    minute: current_query.minute,
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    homeGoals: st.home_goals + 1,
    awayGoals: st.away_goals,
    homeReds: st.home_reds,
    awayReds: st.away_reds,
    totalMinutes: match.total_minutes,
    addedTime: match.added_time,
    liveStats: match.live_stats,
  });
  const qA = localTrQuery({
    minute: current_query.minute,
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    homeGoals: st.home_goals,
    awayGoals: st.away_goals + 1,
    homeReds: st.home_reds,
    awayReds: st.away_reds,
    totalMinutes: match.total_minutes,
    addedTime: match.added_time,
    liveStats: match.live_stats,
  });
  const hSw = Number(((qH.probabilities.home_win - current_query.probabilities.home_win) * 100).toFixed(1));
  const aSw = Number(((qA.probabilities.away_win - current_query.probabilities.away_win) * 100).toFixed(1));
  const analytics = buildLocalAnalytics(match, markers, current_query);
  const coach = buildLocalCoachLab(match, current_query, "home");
  const sp = current_query.scoreline_prediction;

  const talking_points: CasterTalkingPoint[] = [];
  if (sp) {
    talking_points.push({
      id: "tp-exact-score",
      category: "scoreline",
      priority: 1,
      badge_vi: "DỰ BÁO TỈ SỐ",
      badge_en: "EXACT SCORELINE",
      headline_vi: `Tỉ số chung cuộc khả dĩ #1: ${sp.most_likely_score.score} (${(sp.most_likely_score.probability * 100).toFixed(1)}%)`,
      headline_en: `#1 Most Likely Final Score: ${sp.most_likely_score.score} (${(sp.most_likely_score.probability * 100).toFixed(1)}%)`,
      script_vi: `Ma trận Dixon-Coles dự báo tỉ số chung cuộc sáng nhất là ${sp.most_likely_score.score} với tổng bàn thắng kỳ vọng ${sp.projected_final_goals.home.toFixed(2)}–${sp.projected_final_goals.away.toFixed(2)}.`,
      script_en: `Live Dixon-Coles distribution projects ${sp.most_likely_score.score} as the #1 final scoreline (projected FT goals ${sp.projected_final_goals.home.toFixed(2)}–${sp.projected_final_goals.away.toFixed(2)}).`,
      metric_highlight: `${sp.most_likely_score.score}`,
    });
  }
  talking_points.push(
    {
      id: "tp-next-goal",
      category: "next_goal",
      priority: 1,
      badge_vi: "BÀN KẾ TIẾP",
      badge_en: "NEXT GOAL CUE",
      headline_vi: `Đòn bẩy bàn tiếp theo: ${match.home_short} +${hSw}% / ${match.away_short} +${aSw}%`,
      headline_en: `Next-goal swing: ${match.home_short} +${hSw}% / ${match.away_short} +${aSw}%`,
      script_vi: `Nếu ${match.home_team} ghi bàn tới → thắng ${(qH.probabilities.home_win * 100).toFixed(1)}%. Nếu ${match.away_team} ghi bàn → khách thắng ${(qA.probabilities.away_win * 100).toFixed(1)}%.`,
      script_en: `If ${match.home_team} score next → ${(qH.probabilities.home_win * 100).toFixed(1)}% win. If ${match.away_team} score → ${(qA.probabilities.away_win * 100).toFixed(1)}% away win.`,
      metric_highlight: `10' Goal ${(analytics.goal_threat.next_10m * 100).toFixed(0)}%`,
    },
    {
      id: "tp-coach",
      category: "coach_call",
      priority: 2,
      badge_vi: "GÓC NHÌN HLV",
      badge_en: "COACH CALL",
      headline_vi: coach.headline_call_vi,
      headline_en: coach.headline_call_en,
      script_vi: coach.headline_call_vi,
      script_en: coach.headline_call_en,
      metric_highlight: coach.recommended_posture.toUpperCase(),
    }
  );

  return {
    match_id: match.match_id,
    minute: current_query.minute,
    home_team: match.home_team,
    away_team: match.away_team,
    home_short: match.home_short,
    away_short: match.away_short,
    score_text: `${st.home_goals}–${st.away_goals}`,
    next_goal_swing: {
      baseline: current_query.probabilities,
      if_home_scores: qH.probabilities,
      if_away_scores: qA.probabilities,
      home_goal_swing_pct: hSw,
      away_goal_swing_pct: aSw,
      summary_vi: talking_points[0].script_vi,
      summary_en: talking_points[0].script_en,
    },
    talking_points,
    briefing_markdown_vi: `# Báo cáo trực tiếp — ${match.home_team} ${st.home_goals}–${st.away_goals} ${match.away_team}\n- ${coach.headline_call_vi}`,
    briefing_markdown_en: `# Live Tactical Briefing — ${match.home_team} ${st.home_goals}–${st.away_goals} ${match.away_team}\n- ${coach.headline_call_en}`,
  };
}

interface OfflineMatchSeed {
  summary: Omit<MatchSummary, "state" | "probabilities">;
  allEvents: MatchEvent[];
  shots: ShotEvent[];
  roster?: PlayerProfile[];
}

// Offline mode bundles no matches (hand-typed copies of real matches are not real data); custom matches created
// while offline live here for the session.
const OFFLINE_MATCH_SEEDS: Record<string, OfflineMatchSeed> = {};

export function buildLocalFullState(seed: OfflineMatchSeed): MatchFullStateResponse {
  const curMin = seed.summary.current_minute;
  const activeEvents = seed.allEvents.filter((e) => e.minute + e.added_minute <= curMin + 1e-6);

  let hG = 0;
  let aG = 0;
  let hR = 0;
  let aR = 0;
  const ribbon: RibbonPoint[] = [];
  const markers: EventTimelineMarker[] = [];

  const evMap = new Map<number, MatchEvent[]>();
  for (const ev of activeEvents) {
    const t = Math.round(ev.minute + ev.added_minute);
    const arr = evMap.get(t) ?? [];
    arr.push(ev);
    evMap.set(t, arr);
  }

  const maxInt = Math.floor(curMin);
  for (let m = 0; m <= maxInt; m++) {
    const evs = evMap.get(m);
    if (!evs) {
      const q = localTrQuery({
        minute: m,
        lambdaHomePre: seed.summary.lambda_home_pre,
        lambdaAwayPre: seed.summary.lambda_away_pre,
        homeGoals: hG,
        awayGoals: aG,
        homeReds: hR,
        awayReds: aR,
        totalMinutes: seed.summary.total_minutes,
        addedTime: seed.summary.added_time,
        liveStats: seed.summary.live_stats,
      });
      ribbon.push({
        minute: m,
        label: formatMinuteDisplay(m, seed.summary.total_minutes),
        home_win: q.probabilities.home_win,
        draw: q.probabilities.draw,
        away_win: q.probabilities.away_win,
        home_goals: hG,
        away_goals: aG,
        home_reds: hR,
        away_reds: aR,
      });
    } else {
      const qPre = localTrQuery({
        minute: m,
        lambdaHomePre: seed.summary.lambda_home_pre,
        lambdaAwayPre: seed.summary.lambda_away_pre,
        homeGoals: hG,
        awayGoals: aG,
        homeReds: hR,
        awayReds: aR,
        totalMinutes: seed.summary.total_minutes,
        addedTime: seed.summary.added_time,
        liveStats: seed.summary.live_stats,
      });
      ribbon.push({
        minute: Math.max(0, m - 0.01),
        label: formatMinuteDisplay(m, seed.summary.total_minutes),
        home_win: qPre.probabilities.home_win,
        draw: qPre.probabilities.draw,
        away_win: qPre.probabilities.away_win,
        home_goals: hG,
        away_goals: aG,
        home_reds: hR,
        away_reds: aR,
      });
      for (const ev of evs) {
        const stepBefore = localTrQuery({
          minute: m,
          lambdaHomePre: seed.summary.lambda_home_pre,
          lambdaAwayPre: seed.summary.lambda_away_pre,
          homeGoals: hG,
          awayGoals: aG,
          homeReds: hR,
          awayReds: aR,
          totalMinutes: seed.summary.total_minutes,
          addedTime: seed.summary.added_time,
          liveStats: seed.summary.live_stats,
        });
        if (ev.type === "goal") {
          if (ev.team === "home") hG++;
          else aG++;
        } else {
          if (ev.team === "home") hR++;
          else aR++;
        }
        const stepAfter = localTrQuery({
          minute: m,
          lambdaHomePre: seed.summary.lambda_home_pre,
          lambdaAwayPre: seed.summary.lambda_away_pre,
          homeGoals: hG,
          awayGoals: aG,
          homeReds: hR,
          awayReds: aR,
          totalMinutes: seed.summary.total_minutes,
          addedTime: seed.summary.added_time,
          liveStats: seed.summary.live_stats,
        });
        const icon = ev.type === "goal" ? "⚽" : "🟥";
        const lbl = formatMinuteDisplay(m, seed.summary.total_minutes);
        markers.push({
          event: ev,
          score_after: `${hG}-${aG}`,
          prob_before: stepBefore.probabilities,
          prob_after: stepAfter.probabilities,
          home_win_swing: stepAfter.probabilities.home_win - stepBefore.probabilities.home_win,
          away_win_swing: stepAfter.probabilities.away_win - stepBefore.probabilities.away_win,
          summary_vi: `${lbl} ${icon} ${ev.player} (${hG}-${aG})`,
          summary_en: `${lbl} ${icon} ${ev.player} (${hG}-${aG})`,
        });
      }
      const qPost = localTrQuery({
        minute: m,
        lambdaHomePre: seed.summary.lambda_home_pre,
        lambdaAwayPre: seed.summary.lambda_away_pre,
        homeGoals: hG,
        awayGoals: aG,
        homeReds: hR,
        awayReds: aR,
        totalMinutes: seed.summary.total_minutes,
        addedTime: seed.summary.added_time,
        liveStats: seed.summary.live_stats,
      });
      ribbon.push({
        minute: m,
        label: formatMinuteDisplay(m, seed.summary.total_minutes),
        home_win: qPost.probabilities.home_win,
        draw: qPost.probabilities.draw,
        away_win: qPost.probabilities.away_win,
        home_goals: hG,
        away_goals: aG,
        home_reds: hR,
        away_reds: aR,
        event_id: evs[evs.length - 1].id,
        is_post_event: true,
      });
    }
  }

  const currentQuery = localTrQuery({
    minute: curMin,
    lambdaHomePre: seed.summary.lambda_home_pre,
    lambdaAwayPre: seed.summary.lambda_away_pre,
    homeGoals: hG,
    awayGoals: aG,
    homeReds: hR,
    awayReds: aR,
    totalMinutes: seed.summary.total_minutes,
    addedTime: seed.summary.added_time,
    liveStats: seed.summary.live_stats,
  });

  return {
    match: {
      ...seed.summary,
      state: currentQuery.state,
      probabilities: currentQuery.probabilities,
      most_likely_score: currentQuery.scoreline_prediction?.most_likely_score ?? null,
      projected_final_goals: currentQuery.scoreline_prediction?.projected_final_goals ?? null,
    },
    events: activeEvents,
    markers,
    ribbon,
    current_query: currentQuery,
  };
}

export function getOfflineMatchSummaries(): MatchSummary[] {
  return Object.values(OFFLINE_MATCH_SEEDS).map((s) => buildLocalFullState(s).match);
}

export function getOfflineMatchState(matchId: string): MatchFullStateResponse | null {
  // Only the bundled replays exist offline: an unknown id must not turn into a different match
  const seed = OFFLINE_MATCH_SEEDS[matchId];
  return seed ? buildLocalFullState(seed) : null;
}

export function createOfflineCustomMatch(req: CustomMatchCreateRequest): MatchFullStateResponse {
  const solved =
    req.home_season_stats && req.away_season_stats
      ? localConvertSeasonStats(req.home_season_stats, req.away_season_stats)
      : null;
  // nothing known about the teams -> the fitted average home / away goals
  const lamH = solved ? solved.lambda_home_pre : req.lambda_home_pre ?? GLOBAL_GOALS[0];
  const lamA = solved ? solved.lambda_away_pre : req.lambda_away_pre ?? GLOBAL_GOALS[1];
  const id = `custom-${Math.random().toString(36).slice(2, 8)}`;
  const homeShort = req.home_team.slice(0, 3).toUpperCase();
  const awayShort = req.away_team.slice(0, 3).toUpperCase();

  // the score / red cards at the start minute become events (their exact minutes are unknown: spread evenly)
  const seedEvents: MatchEvent[] = [];
  const items: [MatchEvent["type"], TeamSide][] = [
    ...Array.from({ length: req.home_goals }, () => ["goal", "home"] as [MatchEvent["type"], TeamSide]),
    ...Array.from({ length: req.away_goals }, () => ["goal", "away"] as [MatchEvent["type"], TeamSide]),
    ...Array.from({ length: req.home_reds }, () => ["red_card", "home"] as [MatchEvent["type"], TeamSide]),
    ...Array.from({ length: req.away_reds }, () => ["red_card", "away"] as [MatchEvent["type"], TeamSide]),
  ];
  if (req.initial_minute > 0) {
    const spacing = Math.max(1, req.initial_minute / (items.length + 1));
    items.forEach(([type, team], k) => {
      seedEvents.push({
        id: `${id}-seed-${k}`,
        minute: Number(Math.min(req.initial_minute, spacing * (k + 1)).toFixed(1)),
        added_minute: 0,
        type,
        team,
        player: team === "home" ? req.home_team : req.away_team,
        detail_vi: "",
        detail_en: "",
      });
    });
  }

  const seed: OfflineMatchSeed = {
    summary: {
      match_id: id,
      mode: "custom",
      league_vi: req.league_vi ?? "Trận Đấu Tự Tạo",
      league_en: req.league_en ?? "Custom Match Tracker",
      home_team: req.home_team,
      away_team: req.away_team,
      home_short: homeShort,
      away_short: awayShort,
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: lamH,
      lambda_away_pre: lamA,
      current_minute: req.initial_minute,
      total_minutes: 90,
      added_time: req.added_time ?? DEFAULT_ADDED_TIME,
      status: "paused",
      playback_speed: 1,
      telemetry_source: solved ? "season_stats" : "custom_xg",
      headline_vi: `λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)})`,
      headline_en: `λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)})`,
      live_stats: DEFAULT_STATS,
      knockout: req.knockout ?? DEFAULT_KO,
      radar: { upset_score: 0, late_goal_tension_10m: 0, tactical_surge_mult: 1, tactical_surge_team: "", tags: [] },
    },
    allEvents: seedEvents,
    shots: [],
  };
  OFFLINE_MATCH_SEEDS[id] = seed;
  const full = buildLocalFullState(seed);
  full.match.radar = localRadar(full.match, full.current_query);
  seed.summary.radar = full.match.radar;
  return full;
}

export function runOfflineWhatIf(
  match: MatchSummary,
  req: WhatIfQueryRequest
): WhatIfSimulationResponse {
  const curMin = match.current_minute;
  const st: MatchStateSnapshot = match.state;
  const qText = (req.question ?? "").toLowerCase();

  let targetMin = req.override_minute ?? curMin;
  const mMatch = qText.match(/(?:phút|minute|min|at|đến)\s*(\d{1,3})|(\d{1,3})\s*'/);
  if (mMatch && req.override_minute === undefined) {
    targetMin = Math.min(match.total_minutes + match.added_time, Number(mMatch[1] ?? mMatch[2]));
  }

  let tHG = req.override_home_goals ?? st.home_goals;
  let tAG = req.override_away_goals ?? st.away_goals;
  let tHR = req.override_home_reds ?? st.home_reds;
  let tAR = req.override_away_reds ?? st.away_reds;
  let compareCur = false;

  if (req.override_minute === undefined) {
    const isAway = qText.includes("khách") || qText.includes("away") || qText.includes(match.away_team.toLowerCase());
    if (qText.includes("gỡ hòa") || qText.includes("equaliz")) {
      if (tHG > tAG) tAG = tHG;
      else if (tAG > tHG) tHG = tAG;
      else {
        tHG += 1;
        tAG += 1;
      }
    } else if (qText.includes("giữ nguyên") || qText.includes("bảo toàn") || qText.includes("hold")) {
      compareCur = true;
      if (!mMatch) targetMin = Math.min(match.total_minutes + match.added_time, curMin + 15);
    } else if (qText.includes("thẻ đỏ") || qText.includes("red card")) {
      if (isAway) tAR += 1;
      else tHR += 1;
    } else {
      if (isAway) tAG += 1;
      else tHG += 1;
    }
  }

  const baseMin = compareCur ? curMin : targetMin;
  const baseline = localTrQuery({
    minute: baseMin,
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    homeGoals: st.home_goals,
    awayGoals: st.away_goals,
    homeReds: st.home_reds,
    awayReds: st.away_reds,
    totalMinutes: match.total_minutes,
    addedTime: match.added_time,
    liveStats: match.live_stats,
  });

  const counterfactual = localTrQuery({
    minute: targetMin,
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    homeGoals: tHG,
    awayGoals: tAG,
    homeReds: tHR,
    awayReds: tAR,
    totalMinutes: match.total_minutes,
    addedTime: match.added_time,
    liveStats: match.live_stats,
  });

  const deltas: MatchProbabilities = {
    home_win: Number((counterfactual.probabilities.home_win - baseline.probabilities.home_win).toFixed(6)),
    draw: Number((counterfactual.probabilities.draw - baseline.probabilities.draw).toFixed(6)),
    away_win: Number((counterfactual.probabilities.away_win - baseline.probabilities.away_win).toFixed(6)),
  };

  const deltaMatrix = counterfactual.score_matrix_11x11.map((row, i) =>
    row.map((val, j) => Number((val - baseline.score_matrix_11x11[i][j]).toFixed(6)))
  );

  const ghost: RibbonPoint[] = [];
  const fullEnd = match.total_minutes + match.added_time;
  for (let m = Math.round(targetMin); m <= fullEnd; m += 2) {
    const gq = localTrQuery({
      minute: m,
      lambdaHomePre: match.lambda_home_pre,
      lambdaAwayPre: match.lambda_away_pre,
      homeGoals: tHG,
      awayGoals: tAG,
      homeReds: tHR,
      awayReds: tAR,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
    ghost.push({
      minute: m,
      label: formatMinuteDisplay(m, match.total_minutes),
      home_win: gq.probabilities.home_win,
      draw: gq.probabilities.draw,
      away_win: gq.probabilities.away_win,
      home_goals: tHG,
      away_goals: tAG,
      home_reds: tHR,
      away_reds: tAR,
    });
  }

  const teamSide: TeamSide = "home";
  const scTxt = counterfactual.scoreline_prediction?.most_likely_score.score ?? `${tHG}-${tAG}`;
  const ansVi = `Ở phút ${Math.round(targetMin)}' (tỉ số ${tHG}–${tAG}): ${match.home_team} thắng ${(counterfactual.probabilities.home_win * 100).toFixed(1)}%, Hòa ${(counterfactual.probabilities.draw * 100).toFixed(1)}%, ${match.away_team} thắng ${(counterfactual.probabilities.away_win * 100).toFixed(1)}% · Tỉ số dự báo #1: ${scTxt}.`;
  const ansEn = `At ${Math.round(targetMin)}' (score ${tHG}–${tAG}): ${match.home_team} win ${(counterfactual.probabilities.home_win * 100).toFixed(1)}%, Draw ${(counterfactual.probabilities.draw * 100).toFixed(1)}%, ${match.away_team} win ${(counterfactual.probabilities.away_win * 100).toFixed(1)}% · #1 Predicted Score: ${scTxt}.`;

  return {
    question: req.question || `${Math.round(targetMin)}' (${tHG}-${tAG})`,
    lang: req.lang,
    scenario: {
      intent_type: compareCur ? "hold_score" : "score_change",
      target_minute: targetMin,
      baseline_minute: baseMin,
      compare_against_current: compareCur,
      target_home_goals: tHG,
      target_away_goals: tAG,
      target_home_reds: tHR,
      target_away_reds: tAR,
      target_team: teamSide,
      parser_source: req.override_minute !== undefined ? "slider" : "rule_engine",
      description_vi: ansVi,
      description_en: ansEn,
    },
    baseline,
    counterfactual,
    deltas,
    delta_matrix_11x11: deltaMatrix,
    ghost_ribbon: ghost,
    survival_probability: null,
    inverse_solution: null,
    answer_vi: ansVi,
    answer_en: ansEn,
    answer: req.lang === "vi" ? ansVi : ansEn,
  };
}

export function runOfflineChainedWhatIf(
  match: MatchSummary,
  steps: ChainedScenarioStep[],
  lang: Language
): ChainedWhatIfResponse {
  const ordered = [...steps].sort((a, b) => a.minute - b.minute);
  const fullEnd = match.total_minutes + match.added_time;
  const baseline = localTrQuery({
    minute: match.current_minute,
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    homeGoals: match.state.home_goals,
    awayGoals: match.state.away_goals,
    homeReds: match.state.home_reds,
    awayReds: match.state.away_reds,
    totalMinutes: match.total_minutes,
    addedTime: match.added_time,
    liveStats: match.live_stats,
  });

  let hG = match.state.home_goals;
  let aG = match.state.away_goals;
  let hR = match.state.home_reds;
  let aR = match.state.away_reds;
  let prevQ = baseline;
  const stepResults: ChainedStepResult[] = [];
  const ghost: RibbonPoint[] = [];

  ordered.forEach((step, idx) => {
    const m = Math.min(fullEnd, Math.max(match.current_minute, step.minute));
    const qPre = localTrQuery({
      minute: m,
      lambdaHomePre: match.lambda_home_pre,
      lambdaAwayPre: match.lambda_away_pre,
      homeGoals: hG,
      awayGoals: aG,
      homeReds: hR,
      awayReds: aR,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
    if (step.event_type === "home_goal") hG++;
    else if (step.event_type === "away_goal") aG++;
    else if (step.event_type === "home_red") hR++;
    else if (step.event_type === "away_red") aR++;
    const qPost = localTrQuery({
      minute: m,
      lambdaHomePre: match.lambda_home_pre,
      lambdaAwayPre: match.lambda_away_pre,
      homeGoals: hG,
      awayGoals: aG,
      homeReds: hR,
      awayReds: aR,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
    const ref = step.event_type === "hold" ? prevQ : qPre;
    stepResults.push({
      step_index: idx + 1,
      minute: m,
      event_type: step.event_type,
      label_vi: step.event_type,
      label_en: step.event_type,
      score_after: `${hG}–${aG}`,
      reds_after: `${hR}–${aR}`,
      probabilities_before: ref.probabilities,
      probabilities_after: qPost.probabilities,
      step_deltas: {
        home_win: Number((qPost.probabilities.home_win - ref.probabilities.home_win).toFixed(5)),
        draw: Number((qPost.probabilities.draw - ref.probabilities.draw).toFixed(5)),
        away_win: Number((qPost.probabilities.away_win - ref.probabilities.away_win).toFixed(5)),
      },
      interval_survival_prob: 0.72,
    });
    ghost.push({
      minute: m,
      label: formatMinuteDisplay(m, match.total_minutes),
      home_win: qPost.probabilities.home_win,
      draw: qPost.probabilities.draw,
      away_win: qPost.probabilities.away_win,
      home_goals: hG,
      away_goals: aG,
      home_reds: hR,
      away_reds: aR,
      is_post_event: true,
    });
    prevQ = qPost;
  });

  const deltaMat = prevQ.score_matrix_11x11.map((row, i) =>
    row.map((val, j) => Number((val - baseline.score_matrix_11x11[i][j]).toFixed(6)))
  );

  return {
    lang,
    baseline,
    final_result: prevQ,
    cumulative_deltas: {
      home_win: Number((prevQ.probabilities.home_win - baseline.probabilities.home_win).toFixed(5)),
      draw: Number((prevQ.probabilities.draw - baseline.probabilities.draw).toFixed(5)),
      away_win: Number((prevQ.probabilities.away_win - baseline.probabilities.away_win).toFixed(5)),
    },
    delta_matrix_11x11: deltaMat,
    steps: stepResults,
    joint_hold_likelihood: 0.55,
    ghost_ribbon: ghost,
    summary_vi: `Chuỗi ${stepResults.length} bước hoàn tất (${hG}–${aG}).`,
    summary_en: `${stepResults.length}-step chain complete (${hG}–${aG}).`,
  };
}

export function getOfflineEmptyAlerts(): AlertRuleResponse[] {
  return [];
}

export function getOfflineCalibrationReport(): ModelCalibrationReport {
  return {
    schema_version: "3.4.0",
    dataset_summary: {
      source: "Hudl / StatsBomb Open Data (Official Event & Lineup Streams)",
      competitions: [
        "Premier League 2015/2016",
        "La Liga 2015/2016",
        "Serie A 2015/2016",
        "1. Bundesliga 2015/2016",
        "Ligue 1 2015/2016",
        "FIFA World Cup 2018",
        "UEFA Euro 2020",
        "FIFA World Cup 2022",
        "1. Bundesliga 2023/2024 (Bayer Leverkusen)",
        "Premier League 2003/2004 (Arsenal Invincibles)",
        "UEFA Euro 2024",
        "CONMEBOL Copa America 2024",
        "Africa Cup of Nations 2023",
        "UEFA Champions League 2004/05 Final",
        "UEFA Champions League 2017/18 Final",
        "UEFA Champions League 2018/19 Final",
      ],
      total_matches: 1940,
      train_matches: 1802,
      test_matches: 138,
      total_shots_fitted: 47750,
      total_pitch_events: 6821452,
    },
    dixon_coles_rho: -0.0759,
    bayesian_prior_kappa: 0.07,
    extra_time_intensity_factor: 0.2288,
    time_intensity_15min_shares: [0.13344, 0.14848, 0.17924, 0.17738, 0.17623, 0.18525],
    shot_xg_brier: 0.0707,
    shot_xg_roc_auc: 0.7411,
    shot_xg_pr_auc: 0.2312,
    shot_xg_f1_max: 0.2837,
    penalty_conversion_rate: 0.7482,
    multiclass_brier: 0.5151,
    multiclass_log_loss: 0.8505,
    rps_overall: 0.149,
    rps_inplay: 0.1412,
    macro_f1_overall: 0.5715,
    weighted_f1_overall: 0.5685,
    macro_roc_auc_overall: 0.7851,
    macro_f1_inplay: 0.5985,
    macro_roc_auc_inplay: 0.8022,
    calibration_ece: 0.0339,
    exact_score_top1_prematch_pct: 19.57,
    exact_score_top3_prematch_pct: 49.28,
    goal_mae_prematch: 0.7947,
    exact_score_top1_inplay_pct: 31.74,
    exact_score_top3_inplay_pct: 67.25,
    goal_mae_inplay: 0.6137,
    checkpoint_accuracy: [
      { minute: 0, top1_exact_pct: 19.57, top3_exact_pct: 49.28, goal_mae: 0.7947, brier: 0.6127 },
      { minute: 15, top1_exact_pct: 19.57, top3_exact_pct: 50.0, goal_mae: 0.7564, brier: 0.5938 },
      { minute: 30, top1_exact_pct: 21.74, top3_exact_pct: 54.35, goal_mae: 0.7178, brier: 0.5529 },
      { minute: 45, top1_exact_pct: 27.54, top3_exact_pct: 63.04, goal_mae: 0.6497, brier: 0.5149 },
      { minute: 60, top1_exact_pct: 37.68, top3_exact_pct: 77.54, goal_mae: 0.5467, brier: 0.4274 },
      { minute: 75, top1_exact_pct: 52.17, top3_exact_pct: 91.3, goal_mae: 0.3981, brier: 0.3889 },
    ],
    reliability_bins: [
      { bin_label: "0–10%", predicted_mean: 0.0366, observed_freq: 0.035, count: 429 },
      { bin_label: "10–20%", predicted_mean: 0.1481, observed_freq: 0.1589, count: 409 },
      { bin_label: "20–30%", predicted_mean: 0.2549, observed_freq: 0.2531, count: 482 },
      { bin_label: "30–40%", predicted_mean: 0.343, observed_freq: 0.414, count: 413 },
      { bin_label: "40–50%", predicted_mean: 0.4469, observed_freq: 0.4856, count: 208 },
      { bin_label: "50–60%", predicted_mean: 0.5444, observed_freq: 0.4184, count: 141 },
      { bin_label: "60–70%", predicted_mean: 0.6481, observed_freq: 0.6061, count: 132 },
      { bin_label: "70–80%", predicted_mean: 0.7496, observed_freq: 0.7089, count: 79 },
      { bin_label: "80–90%", predicted_mean: 0.8511, observed_freq: 0.7129, count: 101 },
      { bin_label: "90–100%", predicted_mean: 0.9634, observed_freq: 0.9667, count: 90 },
    ],
    formation_postures: {
      low_block: { attack_mult: 0.9849, defense_mult: 0.9994, sample_minutes: 28638.9 },
      balanced: { attack_mult: 1.0, defense_mult: 1.0, sample_minutes: 173744.9 },
      high_press: { attack_mult: 1.0339, defense_mult: 1.0151, sample_minutes: 109010.3 },
    },
  };
}

export function getOfflineStatsBombSeasons(): StatsBombSeasonEntry[] {
  return [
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
}

export function getOfflineTeamPresets(): TeamPresetEntry[] {
  // Season records come only from the backend's OpenFootball feed: none are invented offline
  return [];
}

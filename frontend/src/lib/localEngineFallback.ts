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

// Empirically calibrated 5-minute + stoppage goal arrival curve from 1,940 StatsBomb matches (`calibrated_params.json` v3.2.0)
const EMPIRICAL_5M_SHARES: number[] = [
  0.03747, 0.0481, 0.04787, 0.05065, 0.04903, 0.0488,
  0.05389, 0.04949, 0.07586, 0.05342, 0.05828, 0.06568,
  0.05759, 0.05944, 0.0592, 0.0599, 0.06568, 0.05967,
];
const EMPIRICAL_5M_TOTAL = EMPIRICAL_5M_SHARES.reduce((a, b) => a + b, 0);
const STOPPAGE_2H_WEIGHT_PER_MIN = 0.01373;
const CALIBRATED_RHO = -0.0776;
const CALIBRATED_KAPPA = 0.2099;
const GS_PARAMS = {
  lead1Early: -0.12,
  lead1CounterLate: -0.0013,
  trail1Base: 0.0786,
  trail1Late: 0.009,
  lead2Plus: -0.0503,
  trail2Plus: 0.1624,
};
const MOM_WEIGHTS = {
  wShots10m: 0.011,
  wXg5mDecay: 0.0035,
  wXg15mDecay: 0.0022,
  wBoxShots15m: 0.0108,
  wFieldTilt15m: 0.0215,
};
// Mirrored from backend/app/engine/calibrated_params.json (fitted by backend/scripts/fit_and_backtest.py)
const RED_CARD_BETA_SELF = 0.4151;
const RED_CARD_BETA_OPP = 0.5213;
const FATIGUE_ONSET_MIN = 0;
const FATIGUE_DECAY_PER_35M = 0.12;
const FATIGUE_FLOOR = 0.6656;
const POSTURE_MULTS: Partial<Record<PostureKey, [number, number]>> = {
  low_block: [0.9739, 0.9883],
  balanced: [1.0, 1.0],
  high_press: [1.0206, 1.0105],
};
const TIME_BUCKET_TEMPS: [number, number, number] = [0.9805, 0.9676, 0.9834];
const SHOT_XG_WEIGHTS = [-1.26544, -0.1346, 1.34875, 0.07689, -1.2789, 0.99238, -0.24515];

const FACTORIALS: number[] = [1];
for (let k = 1; k <= 26; k++) FACTORIALS[k] = FACTORIALS[k - 1] * k;

const DEFAULT_STATS: LiveTacticalStats = {
  home_xg: 0,
  away_xg: 0,
  home_shots: 0,
  away_shots: 0,
  home_sot: 0,
  away_sot: 0,
  home_big_chances: 0,
  away_big_chances: 0,
  home_possession: 50,
  away_possession: 50,
  home_dangerous_attacks: 0,
  away_dangerous_attacks: 0,
  home_corners: 0,
  away_corners: 0,
};

const DEFAULT_KO: KnockoutConfig = {
  enabled: false,
  is_two_leg: false,
  first_leg_home_goals: 0,
  first_leg_away_goals: 0,
  home_penalty_skill: 0.515,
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
    const angleRad = 2 * Math.atan(3.66 / 11.0);
    return { xg: 0.7297, distanceM: 11.0, angleDeg: Number(((angleRad * 180) / Math.PI).toFixed(1)) };
  }
  const xc = Math.max(0, Math.min(100, xNorm));
  const yc = Math.max(0, Math.min(100, yNorm));
  const distPctX = team === "home" ? 100 - xc : xc;
  const dxM = Math.max(0.6, (distPctX / 100) * 105.0);
  const dyM = (Math.abs(yc - 50) / 100) * 68.0;
  const distanceM = Math.hypot(dxM, dyM);
  const denom = dxM * dxM + dyM * dyM - 3.66 * 3.66;
  const angleRad = Math.max(0.01, Math.min(Math.PI, Math.atan2(7.32 * dxM, Math.max(0.25, denom))));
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
  const prob = 1.0 / (1.0 + Math.exp(-Math.max(-20, Math.min(20, z))));
  return {
    xg: Number(Math.max(0.01, Math.min(0.96, prob)).toFixed(4)),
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

export function computeLocalBayesianMultipliers(
  lambdaHomePre: number,
  lambdaAwayPre: number,
  minute: number,
  stats?: LiveTacticalStats,
  totalMinutes = 90,
  addedTime = 0
): { multH: number; multA: number; liveWeight: number } {
  if (
    !stats ||
    minute <= 3 ||
    (stats.home_xg === 0 && stats.away_xg === 0 && stats.home_shots === 0 && stats.away_shots === 0)
  ) {
    return { multH: 1, multA: 1, liveWeight: 0 };
  }
  const phiRem = phiTimeLocal(minute, totalMinutes, addedTime);
  const phiElapsed = Math.max(0.05, 1 - phiRem);
  const proxyH =
    0.26 * stats.home_sot +
    0.035 * Math.max(0, stats.home_shots - stats.home_sot) +
    0.2 * stats.home_big_chances +
    0.012 * stats.home_dangerous_attacks;
  const proxyA =
    0.26 * stats.away_sot +
    0.035 * Math.max(0, stats.away_shots - stats.away_sot) +
    0.2 * stats.away_big_chances +
    0.012 * stats.away_dangerous_attacks;
  const sigH = stats.home_xg > 0 || stats.away_xg > 0 ? 0.72 * stats.home_xg + 0.28 * proxyH : proxyH;
  const sigA = stats.home_xg > 0 || stats.away_xg > 0 ? 0.72 * stats.away_xg + 0.28 * proxyA : proxyA;
  const possEdge = (stats.home_possession - 50) / 100;
  let paceH = (sigH / phiElapsed) * (1 + 0.12 * possEdge);
  let paceA = (sigA / phiElapsed) * (1 - 0.12 * possEdge);

  let microTilt = 0;
  const rollDiff = (stats.home_shots_10m ?? 0) - (stats.away_shots_10m ?? 0);
  if (rollDiff !== 0) microTilt += MOM_WEIGHTS.wShots10m * Math.tanh(rollDiff / 4.0);
  const xg5Diff = (stats.home_xg_5m_decay ?? 0) - (stats.away_xg_5m_decay ?? 0);
  if (xg5Diff !== 0) microTilt += MOM_WEIGHTS.wXg5mDecay * Math.tanh(xg5Diff / 0.65);
  const xg15Diff = (stats.home_xg_15m_decay ?? 0) - (stats.away_xg_15m_decay ?? 0);
  if (xg15Diff !== 0) microTilt += MOM_WEIGHTS.wXg15mDecay * Math.tanh(xg15Diff / 1.1);
  const box15Diff = (stats.home_box_shots_15m ?? 0) - (stats.away_box_shots_15m ?? 0);
  if (box15Diff !== 0) microTilt += MOM_WEIGHTS.wBoxShots15m * Math.tanh(box15Diff / 3.0);
  if (stats.home_field_tilt_15m !== undefined && stats.home_field_tilt_15m !== null) {
    const ftEdge = stats.home_field_tilt_15m - 0.5;
    if (Math.abs(ftEdge) > 1e-6) microTilt += MOM_WEIGHTS.wFieldTilt15m * Math.tanh(ftEdge / 0.25);
  }
  if (microTilt !== 0) {
    microTilt = Math.max(-0.22, Math.min(0.22, microTilt));
    paceH *= 1 + microTilt;
    paceA *= 1 - microTilt;
  }

  let w = (CALIBRATED_KAPPA * phiElapsed) / (1 + CALIBRATED_KAPPA * phiElapsed);
  if (minute < 15) w *= minute / 15;
  const postH = (1 - w) * lambdaHomePre + w * paceH;
  const postA = (1 - w) * lambdaAwayPre + w * paceA;
  return {
    multH: Number(Math.max(0.65, Math.min(1.5, postH / Math.max(0.05, lambdaHomePre))).toFixed(4)),
    multA: Number(Math.max(0.65, Math.min(1.5, postA / Math.max(0.05, lambdaAwayPre))).toFixed(4)),
    liveWeight: Number(w.toFixed(4)),
  };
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
  const addedTime = params.addedTime ?? 3;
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

  const diff = gH - gA;
  const scale = Math.max(1, totalMinutes) / 90;
  const tEquiv = params.minute / scale;
  const lateRamp = Math.max(0, Math.min(1, (tEquiv - 65) / 25));
  let psiH = 1.0;
  let psiA = 1.0;
  if (diff !== 0) {
    let lead: number;
    let trail: number;
    if (Math.abs(diff) === 1) {
      lead = Math.max(
        0.8,
        Math.min(1.25, 1 + GS_PARAMS.lead1Early * (1 - lateRamp) + GS_PARAMS.lead1CounterLate * lateRamp)
      );
      trail = Math.max(0.85, Math.min(1.32, 1 + GS_PARAMS.trail1Base + GS_PARAMS.trail1Late * lateRamp));
    } else {
      lead = Math.max(0.78, Math.min(1.25, 1 + GS_PARAMS.lead2Plus));
      trail = Math.max(0.85, Math.min(1.3, 1 + GS_PARAMS.trail2Plus));
    }
    if (diff > 0) {
      psiH = lead;
      psiA = trail;
    } else {
      psiH = trail;
      psiA = lead;
    }
  }

  const gammaH = Math.exp(-RED_CARD_BETA_SELF * rH + RED_CARD_BETA_OPP * rA);
  const gammaA = Math.exp(-RED_CARD_BETA_SELF * rA + RED_CARD_BETA_OPP * rH);

  const lamH = params.lambdaHomePre * multH * phi * gammaH * psiH;
  const lamA = params.lambdaAwayPre * multA * phi * gammaA * psiA;
  const rho = rho0 * phi;

  const matrix: number[][] = Array.from({ length: 11 }, () => Array(11).fill(0));
  for (let di = 0; di <= 20; di++) {
    const pH = poissonPmf(di, lamH);
    for (let dj = 0; dj <= 20; dj++) {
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

export function localConvertSeasonStats(
  homeStats: TeamSeasonStatsInput,
  awayStats: TeamSeasonStatsInput,
  leagueAvg = 1.36,
  homeAdvantage = 1.09
): TeamStrengthConvertResponse {
  const priorM = 5.0;
  const shrunk = (st: TeamSeasonStatsInput) => {
    const mp = Math.max(1, st.matches_played);
    const gf = st.goals_for != null ? st.goals_for / mp : null;
    const ga = st.goals_against != null ? st.goals_against / mp : null;
    const rawAtt =
      st.xg_for_per90 != null && gf != null
        ? 0.68 * st.xg_for_per90 + 0.32 * gf
        : st.xg_for_per90 ?? gf ?? leagueAvg;
    const rawDef =
      st.xga_per90 != null && ga != null
        ? 0.68 * st.xga_per90 + 0.32 * ga
        : st.xga_per90 ?? ga ?? leagueAvg;
    return {
      att: (mp * rawAtt + priorM * leagueAvg) / (mp + priorM),
      def: (mp * rawDef + priorM * leagueAvg) / (mp + priorM),
    };
  };
  const h = shrunk(homeStats);
  const a = shrunk(awayStats);
  const lamH = Number(Math.max(0.25, Math.min(4.2, ((h.att * a.def) / leagueAvg) * Math.sqrt(homeAdvantage))).toFixed(2));
  const lamA = Number(Math.max(0.25, Math.min(4.2, (a.att * h.def) / leagueAvg / Math.sqrt(homeAdvantage))).toFixed(2));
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
    rating_summary_vi: `Hiệu chỉnh Empirical-Bayes từ thống kê mùa giải: λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)}).`,
    rating_summary_en: `Empirical-Bayes priors from season stats: λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)}).`,
  };
}

export function localConvertTeamStrength(
  homeAttack: number,
  homeDefense: number,
  awayAttack: number,
  awayDefense: number,
  homeAdvantage = 1.12
): TeamStrengthConvertResponse {
  const hAtt = Math.max(1, Math.min(100, Math.round(homeAttack)));
  const hDef = Math.max(1, Math.min(100, Math.round(homeDefense)));
  const aAtt = Math.max(1, Math.min(100, Math.round(awayAttack)));
  const aDef = Math.max(1, Math.min(100, Math.round(awayDefense)));
  const hfa = Math.max(1.0, Math.min(1.35, homeAdvantage));

  const rawH = 1.36 * Math.exp(0.022 * (hAtt - 75) - 0.02 * (aDef - 75)) * hfa;
  const rawA = (1.36 * Math.exp(0.022 * (aAtt - 75) - 0.02 * (hDef - 75))) / Math.sqrt(hfa);
  const lamH = Number(Math.max(0.25, Math.min(4.2, rawH)).toFixed(2));
  const lamA = Number(Math.max(0.25, Math.min(4.2, rawA)).toFixed(2));

  const kickoff = localTrQuery({
    minute: 0,
    lambdaHomePre: lamH,
    lambdaAwayPre: lamA,
    homeGoals: 0,
    awayGoals: 0,
    homeReds: 0,
    awayReds: 0,
    addedTime: 0,
  });

  return {
    lambda_home_pre: lamH,
    lambda_away_pre: lamA,
    kickoff_probabilities: kickoff.probabilities,
    most_likely_score: kickoff.top_exact_scores[0] ?? null,
    top_scores: kickoff.top_exact_scores.slice(0, 3),
    rating_summary_vi: `Chỉ số công–thủ quy đổi ra xG đầu trận: ${lamH.toFixed(2)} vs ${lamA.toFixed(2)}.`,
    rating_summary_en: `Attack/defense ratings project pre-match xG of ${lamH.toFixed(2)} vs ${lamA.toFixed(2)}.`,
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
  if (distX > 18) return "long_range";
  if (sh.y >= 36 && sh.y <= 64) return "central_box";
  if (sh.team === "home") return sh.y < 36 ? "left_channel" : "right_channel";
  return sh.y < 36 ? "right_channel" : "left_channel";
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
    const topZ = [...pitch_zones].sort((a, b) => (isH ? b.home_xg - a.home_xg : b.away_xg - a.away_xg))[0];
    return {
      team: side,
      goals,
      xg: Number(xg.toFixed(2)),
      finishing_delta: delta,
      shots: shCnt,
      sot: isH ? stats.home_sot : stats.away_sot,
      big_chances: isH ? stats.home_big_chances : stats.away_big_chances,
      xg_per_shot: shCnt > 0 ? Number((xg / shCnt).toFixed(2)) : 0,
      primary_zone_vi: topZ.label_vi,
      primary_zone_en: topZ.label_en,
      verdict_vi: delta >= 0.45 ? "Dứt điểm sắc bén vượt xG" : delta <= -0.55 ? "Phung phí cơ hội so với xG" : "Dứt điểm đúng kỳ vọng xG",
      verdict_en: delta >= 0.45 ? "Clinical finishing above xG" : delta <= -0.55 ? "Under-finishing shot quality" : "Finishing in line with xG",
    };
  };

  return { pitch_zones, home_finishing: buildDiag("home"), away_finishing: buildDiag("away") };
}

function buildDefaultLocalRoster(match: MatchSummary): PlayerProfile[] {
  const seeded = OFFLINE_MATCH_SEEDS[match.match_id]?.roster;
  if (seeded && seeded.length > 0) return seeded;
  const roles: [string, "GK" | "DF" | "MF" | "FW", boolean, number, number, number, number][] = [
    ["GK #1", "GK", true, 0.0, 0.01, 0.09, 0.45],
    ["CB #4", "DF", true, 0.04, 0.03, 0.18, 0.66],
    ["DM #6", "MF", true, 0.06, 0.09, 0.16, 0.75],
    ["AM #10", "MF", true, 0.19, 0.24, 0.03, 0.82],
    ["LW #11", "FW", true, 0.23, 0.18, -0.03, 0.81],
    ["ST #9", "FW", true, 0.36, 0.12, -0.05, 0.87],
    ["Impact ST #19", "FW", false, 0.42, 0.15, -0.04, 0.85],
    ["Direct Winger #17", "FW", false, 0.29, 0.23, -0.02, 0.80],
    ["Anchor DM #16", "MF", false, 0.05, 0.07, 0.21, 0.74],
    ["Lock CB #15", "DF", false, 0.03, 0.02, 0.23, 0.65],
  ];
  const out: PlayerProfile[] = [];
  (["home", "away"] as TeamSide[]).forEach((side) => {
    const tName = side === "home" ? match.home_short : match.away_short;
    const mins = match.current_minute;
    const fat =
      mins > FATIGUE_ONSET_MIN
        ? Math.max(FATIGUE_FLOOR, 1 - FATIGUE_DECAY_PER_35M * ((mins - FATIGUE_ONSET_MIN) / 35))
        : 1.0;
    roles.forEach(([r, pos, st, xg, xa, df, pc], idx) => {
      out.push({
        player_id: `${side}-loc-${idx}`,
        name: `${tName} ${r}`,
        team: side,
        jersey: idx + 1,
        position: pos,
        is_starter: st,
        is_on_pitch: st,
        minutes_played: st ? mins : 0,
        fatigue_factor: st ? Number(fat.toFixed(3)) : 1,
        xg_per90: xg,
        xa_per90: xa,
        defensive_impact_per90: df,
        penalty_conversion: pc,
        gk_penalty_save_pct: pos === "GK" ? 0.21 : 0.05,
        source: "offline_prior",
      });
    });
  });
  return out;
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

  // Pure causal Event-Driven Attack Momentum Wave (zero synthetic sin/cos!)
  const wave: MomentumBarPoint[] = [];
  const endM = Math.max(1, Math.round(match.current_minute));
  let carry = 0;
  const decay = Math.exp(-0.48);
  for (let m = 1; m <= endM; m++) {
    let imp = 0;
    for (const sh of seedShots) {
      if (Math.ceil(sh.minute) === m) {
        const sgn = sh.team === "home" ? 1 : -1;
        const boost = sh.outcome === "goal" ? 1.3 : sh.outcome === "saved" ? 1.1 : 1.0;
        imp += sgn * (24 + 96 * sh.xg) * boost;
      }
    }
    carry = carry * decay + imp;
    const val = Math.abs(carry) < 0.05 ? 0 : Math.max(-98, Math.min(98, carry));
    wave.push({ minute: m, pressure: Number(val.toFixed(1)) });
  }

  const board: PlayerWPAEntry[] = markers.map((mk) => ({
    player: mk.event.player || "Player",
    team: mk.event.team,
    goals: mk.event.type === "goal" ? 1 : 0,
    red_cards: mk.event.type === "red_card" ? 1 : 0,
    shots: mk.event.type === "goal" ? 1 : 0,
    xg: mk.event.type === "goal" ? 0.32 : 0,
    total_wpa: mk.event.team === "home" ? mk.home_win_swing : mk.away_win_swing,
    peak_moment_minute: mk.event.minute,
    peak_moment_vi: mk.summary_vi,
    peak_moment_en: mk.summary_en,
  }));
  board.sort((a, b) => b.total_wpa - a.total_wpa);

  const roster = buildDefaultLocalRoster(match);
  const hOutfield = roster.filter((p) => p.team === "home" && p.position !== "GK").slice(0, 5);
  const aOutfield = roster.filter((p) => p.team === "away" && p.position !== "GK").slice(0, 5);
  const hGk = roster.find((p) => p.team === "home" && p.position === "GK");
  const aGk = roster.find((p) => p.team === "away" && p.position === "GK");

  const shootout_detail: PenaltyShootoutDetail = {
    home_shootout_win_prob: 0.52,
    away_shootout_win_prob: 0.48,
    sudden_death_prob: 0.21,
    home_gk_name: hGk?.name ?? `${match.home_short} GK`,
    away_gk_name: aGk?.name ?? `${match.away_short} GK`,
    home_gk_save_pct: hGk?.gk_penalty_save_pct ?? 0.21,
    away_gk_save_pct: aGk?.gk_penalty_save_pct ?? 0.19,
    home_takers: hOutfield.map((p, idx) => ({
      order: idx + 1,
      player: p.name,
      position: p.position,
      base_conversion: p.penalty_conversion,
      effective_conversion: p.penalty_conversion,
    })),
    away_takers: aOutfield.map((p, idx) => ({
      order: idx + 1,
      player: p.name,
      position: p.position,
      base_conversion: p.penalty_conversion,
      effective_conversion: p.penalty_conversion,
    })),
    source: "markov_5taker",
  };

  const ko: KnockoutQualificationResult = {
    enabled: match.knockout.enabled,
    is_two_leg: match.knockout.is_two_leg,
    aggregate_home: match.state.home_goals + (match.knockout.is_two_leg ? match.knockout.first_leg_home_goals : 0),
    aggregate_away: match.state.away_goals + (match.knockout.is_two_leg ? match.knockout.first_leg_away_goals : 0),
    first_leg_home_goals: match.knockout.first_leg_home_goals,
    first_leg_away_goals: match.knockout.first_leg_away_goals,
    home_qualify_prob: Number((match.probabilities.home_win + 0.52 * match.probabilities.draw).toFixed(4)),
    away_qualify_prob: Number((match.probabilities.away_win + 0.48 * match.probabilities.draw).toFixed(4)),
    extra_time_prob: match.knockout.enabled ? match.probabilities.draw : 0,
    penalties_prob: match.knockout.enabled ? Number((match.probabilities.draw * 0.45).toFixed(4)) : 0,
    home_qualify_90: match.probabilities.home_win,
    away_qualify_90: match.probabilities.away_win,
    home_qualify_et: Number((match.probabilities.draw * 0.28).toFixed(4)),
    away_qualify_et: Number((match.probabilities.draw * 0.27).toFixed(4)),
    home_qualify_pens: Number((match.probabilities.draw * 0.23).toFixed(4)),
    away_qualify_pens: Number((match.probabilities.draw * 0.22).toFixed(4)),
    shootout_detail,
  };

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
      signal_summary_vi: "Cập nhật hậu nghiệm Bayesian hiệu chỉnh trên dữ liệu StatsBomb.",
      signal_summary_en: "StatsBomb-calibrated Empirical-Bayes updating active.",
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
  const focusTeam = focusSide === "home" ? match.home_team : match.away_team;
  const oppTeam = focusSide === "home" ? match.away_team : match.home_team;

  const evalMults = (attM: number, defM: number) => {
    const qSim = localTrQuery({
      minute: query.minute,
      lambdaHomePre: match.lambda_home_pre * (focusSide === "home" ? attM : defM),
      lambdaAwayPre: match.lambda_away_pre * (focusSide === "home" ? defM : attM),
      homeGoals: query.state.home_goals,
      awayGoals: query.state.away_goals,
      homeReds: query.state.home_reds,
      awayReds: query.state.away_reds,
      totalMinutes: match.total_minutes,
      addedTime: match.added_time,
      liveStats: match.live_stats,
    });
    const gt = buildLocalGoalThreat(match, qSim);
    const winP = focusSide === "home" ? qSim.probabilities.home_win : qSim.probabilities.away_win;
    const lossP = focusSide === "home" ? qSim.probabilities.away_win : qSim.probabilities.home_win;
    const csP = focusSide === "home" ? gt.home_clean_sheet : gt.away_clean_sheet;
    const c10 = focusSide === "home" ? gt.home_concede_10m : gt.away_concede_10m;
    const qualP = match.knockout.enabled ? Number((winP + 0.5 * qSim.probabilities.draw).toFixed(4)) : null;
    return { winP, drawP: qSim.probabilities.draw, lossP, csP, c10, qualP };
  };

  const base = evalMults(1, 1);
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
    const r = evalMults(att, def);
    const score = r.qualP !== null ? r.qualP : (3 * r.winP + r.drawP) / 3;
    if (score > bestScore) {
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
      clean_sheet_prob: r.csP,
      concede_10m_prob: r.c10,
      qualify_prob: r.qualP,
      qualify_delta: r.qualP !== null && base.qualP !== null ? Number((r.qualP - base.qualP).toFixed(4)) : null,
      is_recommended: false,
      rationale_vi: `Nguy cơ thủng lưới 10' tới: ${(r.c10 * 100).toFixed(1)}% · Giữ sạch lưới ${(r.csP * 100).toFixed(1)}%.`,
      rationale_en: `Next-10' conceding risk: ${(r.c10 * 100).toFixed(1)}% · Clean sheet ${(r.csP * 100).toFixed(1)}%.`,
    };
  });
  postures.forEach((p) => {
    p.is_recommended = p.posture === bestPosture;
  });
  const rec = postures.find((p) => p.is_recommended) ?? postures[1];

  const roster = buildDefaultLocalRoster(match);
  const onPitch = roster.filter((p) => p.team === focusSide && p.is_on_pitch);
  const bench = roster.filter((p) => p.team === focusSide && !p.is_on_pitch);
  const startersOut = onPitch.filter((p) => p.position !== "GK");
  const subsIn = bench.filter((p) => p.position !== "GK");

  const player_swaps: PlayerSwapRecommendation[] = [];
  for (const stOut of startersOut.slice(0, 3)) {
    for (const sbIn of subsIn.slice(0, 3)) {
      const fat = stOut.fatigue_factor || 0.9;
      const attOut = (stOut.xg_per90 + 0.7 * stOut.xa_per90) * fat;
      const attIn = sbIn.xg_per90 + 0.7 * sbIn.xa_per90;
      const attM = Math.max(0.75, Math.min(1.4, 1 + (attIn - attOut) / 1.2));
      const defM = Math.max(0.75, Math.min(1.3, 1 - (sbIn.defensive_impact_per90 - stOut.defensive_impact_per90 * fat)));
      const r = evalMults(attM, defM);
      const wd = Number((r.winP - base.winP).toFixed(4));
      const c10d = Number((r.c10 - base.c10).toFixed(4));
      const fatPct = Number(((1 - fat) * 100).toFixed(1));
      player_swaps.push({
        swap_id: `${stOut.player_id}__to__${sbIn.player_id}`,
        starter_out: stOut,
        sub_in: sbIn,
        starter_fatigue_pct: fatPct,
        attack_mult: Number(attM.toFixed(4)),
        defense_mult: Number(defM.toFixed(4)),
        attack_delta_pct: Number(((attM - 1) * 100).toFixed(1)),
        defense_delta_pct: Number(((defM - 1) * 100).toFixed(1)),
        win_prob: Number(r.winP.toFixed(4)),
        win_delta: wd,
        concede_10m_delta: c10d,
        qualify_delta: r.qualP !== null && base.qualP !== null ? Number((r.qualP - base.qualP).toFixed(4)) : null,
        projected_goals_delta: Number((0.4 * (attM - defM)).toFixed(3)),
        rationale_vi: `Rút ${stOut.name} → Tung ${sbIn.name} (${sbIn.xg_per90.toFixed(2)} xG/90).`,
        rationale_en: `Off ${stOut.name} → On ${sbIn.name} (${sbIn.xg_per90.toFixed(2)} xG/90).`,
      });
    }
  }
  player_swaps.sort((a, b) => (b.qualify_delta ?? b.win_delta) - (a.qualify_delta ?? a.win_delta));
  const topSwaps = player_swaps.slice(0, 5);
  const substitutions: SubstitutionImpactOption[] = topSwaps.map((sw) => ({
    sub_key: sw.swap_id,
    label_vi: `${sw.sub_in.name} thay ${sw.starter_out.name}`,
    label_en: `${sw.sub_in.name} for ${sw.starter_out.name}`,
    role_tag: `${sw.starter_out.position}→${sw.sub_in.position} · ATT ${sw.attack_delta_pct >= 0 ? "+" : ""}${Math.round(sw.attack_delta_pct)}%`,
    attack_delta_pct: Math.round(sw.attack_delta_pct),
    defense_delta_pct: Math.round(sw.defense_delta_pct),
    win_prob: sw.win_prob,
    win_delta: sw.win_delta,
    concede_10m_delta: sw.concede_10m_delta,
    qualify_delta: sw.qualify_delta,
    summary_vi: sw.rationale_vi,
    summary_en: sw.rationale_en,
  }));

  const pivot_curve: PivotMinutePoint[] = [];
  for (let m = Math.max(5, Math.floor(query.minute)); m <= 90; m += 5) {
    pivot_curve.push({
      minute: m,
      low_block_win: postures[0].win_prob,
      balanced_win: postures[1].win_prob,
      high_press_win: postures[2].win_prob,
      optimal_posture: bestPosture,
    });
  }

  return {
    match_id: match.match_id,
    minute: query.minute,
    focus_side: focusSide,
    focus_team: focusTeam,
    opponent_team: oppTeam,
    baseline_win_prob: base.winP,
    baseline_draw_prob: base.drawP,
    baseline_loss_prob: base.lossP,
    baseline_qualify_prob: base.qualP,
    recommended_posture: bestPosture,
    headline_call_vi: `Khuyến nghị cho HLV ${focusTeam}: ${rec.label_vi} (${rec.formation_hint}).`,
    headline_call_en: `Coach call for ${focusTeam}: ${rec.label_en} (${rec.formation_hint}).`,
    optimal_lockdown_minute: rec.posture === "low_block" ? Math.round(query.minute) : null,
    posture_source: "statsbomb_calibrated",
    postures,
    substitutions,
    player_swaps: topSwaps,
    on_pitch_roster: onPitch,
    bench_roster: bench,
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

const OFFLINE_MATCH_SEEDS: Record<string, OfflineMatchSeed> = {
  "sb-3943043": {
    summary: {
      match_id: "sb-3943043",
      mode: "live",
      league_vi: "UEFA Euro 2024 · Chung Kết (Dữ Liệu StatsBomb Thực)",
      league_en: "UEFA Euro 2024 · Final (Real StatsBomb Telemetry)",
      home_team: "Spain",
      away_team: "England",
      home_short: "ESP",
      away_short: "ENG",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.05,
      lambda_away_pre: 0.96,
      current_minute: 70,
      total_minutes: 90,
      added_time: 5,
      status: "live",
      playback_speed: 1,
      telemetry_source: "statsbomb",
      headline_vi: "Tây Ban Nha 1–0 Anh phút 70' (trước khi Palmer 73' & Oyarzabal 86' vào sân ghi bàn!)",
      headline_en: "Spain 1–0 England at 70' — right before subs Cole Palmer (73') & Mikel Oyarzabal (86') strike!",
      live_stats: { ...DEFAULT_STATS, home_xg: 1.18, away_xg: 0.34, home_shots: 11, away_shots: 5, home_sot: 4, away_sot: 1, home_possession: 63.5, away_possession: 36.5 },
      knockout: { enabled: true, is_two_leg: false, first_leg_home_goals: 0, first_leg_away_goals: 0, home_penalty_skill: 0.52 },
      radar: { upset_score: 0, late_goal_tension_10m: 0.27, tactical_surge_mult: 1.18, tactical_surge_team: "ESP", tags: ["knockout", "tactical_surge"] },
    },
    allEvents: [
      { id: "sb-e1", minute: 46.1, added_minute: 0, type: "goal", team: "home", player: "Nico Williams", detail_vi: "xG 0.11", detail_en: "xG 0.11" },
      { id: "sb-e2", minute: 72.1, added_minute: 0, type: "goal", team: "away", player: "Cole Palmer", detail_vi: "xG 0.04", detail_en: "xG 0.04" },
      { id: "sb-e3", minute: 85.9, added_minute: 0, type: "goal", team: "home", player: "Mikel Oyarzabal", detail_vi: "xG 0.28", detail_en: "xG 0.28" },
    ],
    shots: [
      { id: "s1", minute: 46.1, team: "home", player: "Nico Williams", x: 89.2, y: 36.5, xg: 0.11, outcome: "goal", body_part: "left_foot" },
      { id: "s2", minute: 55.2, team: "home", player: "Dani Olmo", x: 87.5, y: 52.0, xg: 0.24, outcome: "off_target", body_part: "left_foot" },
      { id: "s3", minute: 65.4, team: "home", player: "Lamine Yamal", x: 88.0, y: 63.0, xg: 0.19, outcome: "saved", body_part: "left_foot" },
    ],
  },
  "sb-3942226": {
    summary: {
      match_id: "sb-3942226",
      mode: "replay",
      league_vi: "UEFA Euro 2024 · Tứ Kết Hiệp Phụ & Thẻ Đỏ (StatsBomb)",
      league_en: "UEFA Euro 2024 · Quarter-Final ET & Red Card (StatsBomb)",
      home_team: "Spain",
      away_team: "Germany",
      home_short: "ESP",
      away_short: "GER",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.24,
      lambda_away_pre: 1.21,
      current_minute: 82,
      total_minutes: 120,
      added_time: 6,
      status: "paused",
      playback_speed: 5,
      telemetry_source: "statsbomb",
      headline_vi: "Tây Ban Nha 1–0 Đức phút 82' trước bàn gỡ Wirtz 89', Hiệp phụ & bàn thắng Merino!",
      headline_en: "Spain 1–0 Germany at 82' before Wirtz's 89' equalizer, Extra Time & Merino's winner!",
      live_stats: { ...DEFAULT_STATS, home_xg: 1.12, away_xg: 1.38, home_shots: 13, away_shots: 16, home_sot: 5, away_sot: 5, home_possession: 48, away_possession: 52 },
      knockout: { enabled: true, is_two_leg: false, first_leg_home_goals: 0, first_leg_away_goals: 0, home_penalty_skill: 0.51 },
      radar: { upset_score: 0, late_goal_tension_10m: 0.34, tactical_surge_mult: 1.22, tactical_surge_team: "GER", tags: ["knockout", "goal_tension"] },
    },
    allEvents: [
      { id: "sg-1", minute: 50.8, added_minute: 0, type: "goal", team: "home", player: "Dani Olmo", detail_vi: "xG 0.14", detail_en: "xG 0.14" },
      { id: "sg-2", minute: 88.4, added_minute: 0, type: "goal", team: "away", player: "Florian Wirtz", detail_vi: "xG 0.17", detail_en: "xG 0.17" },
      { id: "sg-3", minute: 118.6, added_minute: 0, type: "goal", team: "home", player: "Mikel Merino", detail_vi: "xG 0.21", detail_en: "xG 0.21" },
    ],
    shots: [
      { id: "sgs1", minute: 50.8, team: "home", player: "Dani Olmo", x: 87.5, y: 50.2, xg: 0.14, outcome: "goal", body_part: "right_foot" },
    ],
  },
  "sb-3869685": {
    summary: {
      match_id: "sb-3869685",
      mode: "replay",
      league_vi: "World Cup 2022 · Chung Kết Lịch Sử 3–3 (StatsBomb)",
      league_en: "FIFA World Cup 2022 · Final 3–3 & Shootout (StatsBomb)",
      home_team: "Argentina",
      away_team: "France",
      home_short: "ARG",
      away_short: "FRA",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.38,
      lambda_away_pre: 1.29,
      current_minute: 78,
      total_minutes: 120,
      added_time: 8,
      status: "paused",
      playback_speed: 5,
      telemetry_source: "statsbomb",
      headline_vi: "Argentina 2–0 Pháp phút 78' ngay trước cú đúp Mbappé, Hiệp phụ 3–3 & Luân lưu!",
      headline_en: "Argentina 2–0 France at 78' right before Mbappé's brace, 3–3 Extra Time & Shootout!",
      live_stats: { ...DEFAULT_STATS, home_xg: 1.84, away_xg: 0.19, home_shots: 11, away_shots: 2, home_sot: 6, away_sot: 0, home_possession: 57, away_possession: 43 },
      knockout: { enabled: true, is_two_leg: false, first_leg_home_goals: 0, first_leg_away_goals: 0, home_penalty_skill: 0.56 },
      radar: { upset_score: 0, late_goal_tension_10m: 0.29, tactical_surge_mult: 1.21, tactical_surge_team: "ARG", tags: ["knockout"] },
    },
    allEvents: [
      { id: "wc-1", minute: 22.3, added_minute: 0, type: "goal", team: "home", player: "Lionel Messi", detail_vi: "Penalty", detail_en: "Penalty" },
      { id: "wc-2", minute: 35.6, added_minute: 0, type: "goal", team: "home", player: "Ángel Di María", detail_vi: "xG 0.36", detail_en: "xG 0.36" },
      { id: "wc-3", minute: 79.6, added_minute: 0, type: "goal", team: "away", player: "Kylian Mbappé", detail_vi: "Penalty", detail_en: "Penalty" },
      { id: "wc-4", minute: 80.9, added_minute: 0, type: "goal", team: "away", player: "Kylian Mbappé", detail_vi: "Volley", detail_en: "Volley" },
    ],
    shots: [
      { id: "wcs1", minute: 22.3, team: "home", player: "Lionel Messi", x: 90, y: 50, xg: 0.78, outcome: "goal", body_part: "left_foot" },
      { id: "wcs2", minute: 35.6, team: "home", player: "Ángel Di María", x: 91, y: 42, xg: 0.36, outcome: "goal", body_part: "left_foot" },
    ],
  },
  "sb-2302764": {
    summary: {
      match_id: "sb-2302764",
      mode: "replay",
      league_vi: "Champions League 2005 · Đêm Istanbul 3–3 (StatsBomb)",
      league_en: "Champions League 2005 Final · Miracle of Istanbul (StatsBomb)",
      home_team: "AC Milan",
      away_team: "Liverpool",
      home_short: "MIL",
      away_short: "LIV",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.52,
      lambda_away_pre: 1.28,
      current_minute: 52,
      total_minutes: 120,
      added_time: 4,
      status: "paused",
      playback_speed: 5,
      telemetry_source: "statsbomb",
      headline_vi: "AC Milan 3–0 Liverpool phút 52' với tọa độ cú sút & đội hình thực tế từ StatsBomb!",
      headline_en: "AC Milan 3–0 Liverpool at 52' with real StatsBomb shot coordinates & shootout takers!",
      live_stats: { ...DEFAULT_STATS, home_xg: 1.41, away_xg: 0.24, home_shots: 9, away_shots: 4, home_sot: 5, away_sot: 1, home_possession: 55, away_possession: 45 },
      knockout: { enabled: true, is_two_leg: false, first_leg_home_goals: 0, first_leg_away_goals: 0, home_penalty_skill: 0.48 },
      radar: { upset_score: 0, late_goal_tension_10m: 0.28, tactical_surge_mult: 1.15, tactical_surge_team: "MIL", tags: ["knockout"] },
    },
    allEvents: [
      { id: "ist-1", minute: 0.9, added_minute: 0, type: "goal", team: "home", player: "Paolo Maldini", detail_vi: "", detail_en: "" },
      { id: "ist-2", minute: 38.6, added_minute: 0, type: "goal", team: "home", player: "Hernán Crespo", detail_vi: "", detail_en: "" },
      { id: "ist-3", minute: 43.7, added_minute: 0, type: "goal", team: "home", player: "Hernán Crespo", detail_vi: "", detail_en: "" },
    ],
    shots: [
      { id: "is1", minute: 0.9, team: "home", player: "Paolo Maldini", x: 89, y: 47, xg: 0.22, outcome: "goal", body_part: "right_foot" },
      { id: "is2", minute: 38.6, team: "home", player: "Hernán Crespo", x: 94, y: 51, xg: 0.61, outcome: "goal", body_part: "right_foot" },
      { id: "is3", minute: 43.7, team: "home", player: "Hernán Crespo", x: 90, y: 45, xg: 0.44, outcome: "goal", body_part: "right_foot" },
    ],
  },
  "sb-18245": {
    summary: {
      match_id: "sb-18245",
      mode: "replay",
      league_vi: "Champions League 2018 · Siêu Dự Bị Gareth Bale (StatsBomb)",
      league_en: "Champions League 2018 Final · Bale Bench Impact (StatsBomb)",
      home_team: "Real Madrid",
      away_team: "Liverpool",
      home_short: "RMA",
      away_short: "LIV",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.68,
      lambda_away_pre: 1.48,
      current_minute: 60,
      total_minutes: 90,
      added_time: 4,
      status: "paused",
      playback_speed: 5,
      telemetry_source: "statsbomb",
      headline_vi: "Real Madrid 1–1 Liverpool phút 60' ngay khi HLV Zidane chuẩn bị tung Gareth Bale!",
      headline_en: "Real Madrid 1–1 Liverpool at 60' right as Gareth Bale prepares to enter off the bench!",
      live_stats: { ...DEFAULT_STATS, home_xg: 0.92, away_xg: 1.04, home_shots: 8, away_shots: 9, home_sot: 3, away_sot: 2, home_possession: 62, away_possession: 38 },
      knockout: { enabled: true, is_two_leg: false, first_leg_home_goals: 0, first_leg_away_goals: 0, home_penalty_skill: 0.53 },
      radar: { upset_score: 12, late_goal_tension_10m: 0.36, tactical_surge_mult: 1.14, tactical_surge_team: "RMA", tags: ["knockout", "goal_tension"] },
    },
    allEvents: [
      { id: "rm-1", minute: 50.4, added_minute: 0, type: "goal", team: "home", player: "Karim Benzema", detail_vi: "", detail_en: "" },
      { id: "rm-2", minute: 54.6, added_minute: 0, type: "goal", team: "away", player: "Sadio Mané", detail_vi: "", detail_en: "" },
      { id: "rm-3", minute: 63.3, added_minute: 0, type: "goal", team: "home", player: "Gareth Bale", detail_vi: "Bicycle Kick", detail_en: "Bicycle Kick" },
    ],
    shots: [
      { id: "rms1", minute: 50.4, team: "home", player: "Karim Benzema", x: 88, y: 53, xg: 0.34, outcome: "goal", body_part: "right_foot" },
      { id: "rms2", minute: 54.6, team: "away", player: "Sadio Mané", x: 6, y: 50, xg: 0.62, outcome: "goal", body_part: "left_foot" },
    ],
  },
};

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
  const seed = OFFLINE_MATCH_SEEDS[matchId] ?? OFFLINE_MATCH_SEEDS["sb-3943043"];
  return seed ? buildLocalFullState(seed) : null;
}

export function createOfflineCustomMatch(req: CustomMatchCreateRequest): MatchFullStateResponse {
  const solved =
    req.home_season_stats && req.away_season_stats
      ? localConvertSeasonStats(req.home_season_stats, req.away_season_stats, req.league_avg_goals ?? 1.36)
      : req.home_attack && req.home_defense && req.away_attack && req.away_defense
      ? localConvertTeamStrength(req.home_attack, req.home_defense, req.away_attack, req.away_defense)
      : null;
  const lamH = solved ? solved.lambda_home_pre : req.lambda_home_pre ?? 1.48;
  const lamA = solved ? solved.lambda_away_pre : req.lambda_away_pre ?? 1.22;
  const id = `custom-${Math.random().toString(36).slice(2, 8)}`;
  const seed: OfflineMatchSeed = {
    summary: {
      match_id: id,
      mode: "custom",
      league_vi: req.league_vi ?? "Trận Đấu Tự Tạo",
      league_en: req.league_en ?? "Custom Match Tracker",
      home_team: req.home_team,
      away_team: req.away_team,
      home_short: req.home_team.slice(0, 3).toUpperCase(),
      away_short: req.away_team.slice(0, 3).toUpperCase(),
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: lamH,
      lambda_away_pre: lamA,
      current_minute: req.initial_minute,
      total_minutes: 90,
      added_time: req.added_time,
      status: "paused",
      playback_speed: 1,
      telemetry_source: "custom",
      headline_vi: `λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)})`,
      headline_en: `λ₀ = (${lamH.toFixed(2)}, ${lamA.toFixed(2)})`,
      live_stats: DEFAULT_STATS,
      knockout: req.knockout ?? DEFAULT_KO,
      radar: { upset_score: 0, late_goal_tension_10m: 0.25, tactical_surge_mult: 1.0, tactical_surge_team: req.home_team.slice(0, 3).toUpperCase(), tags: [] },
    },
    allEvents: [],
    shots: [],
  };
  OFFLINE_MATCH_SEEDS[id] = seed;
  return buildLocalFullState(seed);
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
      confidence: 0.95,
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
    dixon_coles_rho: -0.0776,
    bayesian_prior_kappa: 0.2099,
    extra_time_intensity_factor: 0.2288,
    time_intensity_15min_shares: [0.13344, 0.14848, 0.17924, 0.17738, 0.17623, 0.18525],
    shot_xg_brier: 0.0707,
    shot_xg_roc_auc: 0.7411,
    shot_xg_pr_auc: 0.2312,
    shot_xg_f1_max: 0.2837,
    penalty_conversion_rate: 0.7482,
    multiclass_brier: 0.5171,
    multiclass_log_loss: 0.8538,
    rps_overall: 0.1495,
    rps_inplay: 0.1415,
    macro_f1_overall: 0.5661,
    weighted_f1_overall: 0.5641,
    macro_roc_auc_overall: 0.7841,
    macro_f1_inplay: 0.593,
    macro_roc_auc_inplay: 0.8016,
    calibration_ece: 0.0311,
    exact_score_top1_prematch_pct: 21.74,
    exact_score_top3_prematch_pct: 45.65,
    goal_mae_prematch: 0.8005,
    exact_score_top1_inplay_pct: 32.17,
    exact_score_top3_inplay_pct: 66.96,
    goal_mae_inplay: 0.6181,
    checkpoint_accuracy: [
      { minute: 0, top1_exact_pct: 21.74, top3_exact_pct: 45.65, goal_mae: 0.8005, brier: 0.6158 },
      { minute: 15, top1_exact_pct: 20.29, top3_exact_pct: 48.55, goal_mae: 0.7674, brier: 0.5993 },
      { minute: 30, top1_exact_pct: 22.46, top3_exact_pct: 55.07, goal_mae: 0.7236, brier: 0.5568 },
      { minute: 45, top1_exact_pct: 28.26, top3_exact_pct: 63.77, goal_mae: 0.6497, brier: 0.5168 },
      { minute: 60, top1_exact_pct: 37.68, top3_exact_pct: 76.09, goal_mae: 0.5472, brier: 0.4258 },
      { minute: 75, top1_exact_pct: 52.17, top3_exact_pct: 91.3, goal_mae: 0.4027, brier: 0.3879 },
    ],
    reliability_bins: [
      { bin_label: "0–10%", predicted_mean: 0.0386, observed_freq: 0.0394, count: 432 },
      { bin_label: "10–20%", predicted_mean: 0.1502, observed_freq: 0.165, count: 406 },
      { bin_label: "20–30%", predicted_mean: 0.2533, observed_freq: 0.2629, count: 483 },
      { bin_label: "30–40%", predicted_mean: 0.3421, observed_freq: 0.3966, count: 411 },
      { bin_label: "40–50%", predicted_mean: 0.4451, observed_freq: 0.4706, count: 204 },
      { bin_label: "50–60%", predicted_mean: 0.5421, observed_freq: 0.4527, count: 148 },
      { bin_label: "60–70%", predicted_mean: 0.65, observed_freq: 0.5821, count: 134 },
      { bin_label: "70–80%", predicted_mean: 0.7486, observed_freq: 0.726, count: 73 },
      { bin_label: "80–90%", predicted_mean: 0.852, observed_freq: 0.7184, count: 103 },
      { bin_label: "90–100%", predicted_mean: 0.9653, observed_freq: 0.9556, count: 90 },
    ],
    formation_postures: {
      low_block: { attack_mult: 0.9739, defense_mult: 0.9883, sample_minutes: 28638.9 },
      balanced: { attack_mult: 1.0, defense_mult: 1.0, sample_minutes: 173744.9 },
      high_press: { attack_mult: 1.0206, defense_mult: 1.0105, sample_minutes: 109010.3 },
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
  return [
    { team_id: "of-arsenal", team_name: "Arsenal FC", league_code: "en.1", league_name: "Premier League", season: "2025-26", matches_played: 38, goals_for: 84, goals_against: 31 },
    { team_id: "of-liverpool", team_name: "Liverpool FC", league_code: "en.1", league_name: "Premier League", season: "2025-26", matches_played: 38, goals_for: 86, goals_against: 36 },
    { team_id: "of-mancity", team_name: "Manchester City FC", league_code: "en.1", league_name: "Premier League", season: "2025-26", matches_played: 38, goals_for: 82, goals_against: 34 },
    { team_id: "of-realmadrid", team_name: "Real Madrid CF", league_code: "es.1", league_name: "La Liga", season: "2025-26", matches_played: 38, goals_for: 83, goals_against: 33 },
    { team_id: "of-barcelona", team_name: "FC Barcelona", league_code: "es.1", league_name: "La Liga", season: "2025-26", matches_played: 38, goals_for: 92, goals_against: 37 },
    { team_id: "of-bayern", team_name: "FC Bayern München", league_code: "de.1", league_name: "1. Bundesliga", season: "2025-26", matches_played: 34, goals_for: 88, goals_against: 32 },
    { team_id: "of-inter", team_name: "FC Internazionale Milano", league_code: "it.1", league_name: "Serie A", season: "2025-26", matches_played: 38, goals_for: 80, goals_against: 32 },
    { team_id: "of-psg", team_name: "Paris Saint-Germain FC", league_code: "fr.1", league_name: "Ligue 1", season: "2025-26", matches_played: 34, goals_for: 82, goals_against: 29 },
  ];
}

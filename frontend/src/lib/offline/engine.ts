// Offline mirror of the Python engine (backend/app/engine/*): same formulas, same order of operations, same rounding.
// Fitted numbers come from ./calibrated_params.json, a copy of backend/app/engine/calibrated_params.json written by
// backend/scripts/sync_offline_engine.py, which also exports the golden fixtures that parity.test.ts replays here.
import type {
  ExactScoreProbability,
  KnockoutConfig,
  KnockoutQualificationResult,
  LiveTacticalStats,
  MatchProbabilities,
  MatchStateSnapshot,
  PenaltyShootoutDetail,
  PostureKey,
  ScorelinePredictionSummary,
  TeamSeasonStatsInput,
  TeamSide,
  TeamStrengthConvertResponse,
  TrajectoryQueryResult,
} from "@/types/match";
import CAL from "./calibrated_params.json";

type CalibratedParams = typeof CAL;
export const CALIBRATED: CalibratedParams = CAL;

const SHARES_5M: number[] = CAL.time_intensity_5min_shares;
const SHARES_5M_TOTAL = SHARES_5M.reduce((a, b) => a + b, 0);
const CALIBRATED_RHO: number = CAL.dixon_coles_rho;
export const DEFAULT_ADDED_TIME = pyRound(CAL.mean_stoppage_2h_min);

/** The summary fields `clockAt` reads: as the backend sends them, the length and stoppage known now. */
export interface MatchClock {
  mode: string;
  current_minute: number;
  total_minutes: number;
  added_time: number;
}

// backend match_timeline._interp: piecewise-linear through (xs, ys), flat beyond the ends
function interp(x: number, xs: readonly number[], ys: readonly number[]): number {
  if (x <= xs[0]) return ys[0];
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1];
  let j = 0;
  while (j + 1 < xs.length && xs[j + 1] <= x) j++;
  const slope = (ys[j + 1] - ys[j]) / (xs[j + 1] - xs[j]);
  return slope * (x - xs[j]) + ys[j];
}

/**
 * backend match_timeline.expected_stoppage: the final period's stoppage expected at `minute` of a match still being
 * played; the calibrated mean before the period's end, then the stoppage played plus the fitted time still to come,
 * always ending after `minute`; at least `atLeast`.
 */
export function expectedStoppage(minute: number, regulationMinutes: number, atLeast = 0): number {
  const played = minute - regulationMinutes;
  let expected = DEFAULT_ADDED_TIME;
  if (played >= 0) {
    const table = CAL.stoppage_2h_remaining;
    const remaining = interp(played, table.played_min, table.expected_remaining_min);
    expected = Math.max(pyRound(played + remaining), Math.floor(played) + 1);
  }
  return Math.max(expected, atLeast);
}

/**
 * backend ManagedMatch.clock_at, from what the summary says now: [match length, stoppage] as known at `minute`.
 * From the current minute on, and for a custom match, the summary's own (the backend has already applied its rule);
 * before it, regulation until the clock is past 90' of a match now in extra time, and the expected stoppage
 * (`expectedStoppage`). (The backend also gives the real stoppage at or after a replay's final whistle; the summary at
 * the current minute already carries it.)
 */
export function clockAt(s: MatchClock, minute: number): [number, number] {
  if (s.mode === "custom" || minute >= s.current_minute - 1e-9) return [s.total_minutes, s.added_time];
  const total = s.total_minutes > 90 && minute > 90 ? s.total_minutes : 90;
  return [total, expectedStoppage(minute, total)];
}
export const GLOBAL_GOALS: [number, number] = [
  CAL.club_prior.season_fallback.global_home_goals,
  CAL.club_prior.season_fallback.global_away_goals,
];
export const MOMENTUM_SCALES = CAL.momentum_scales;
export const POSTURE_MULTS: Partial<Record<PostureKey, [number, number]>> = Object.fromEntries(
  Object.entries(CAL.formation_postures).map(([k, v]) => [k, [v.attack_mult, v.defense_mult]])
);
export const POSTURE_SAMPLE_MINUTES: Partial<Record<PostureKey, number>> = Object.fromEntries(
  Object.entries(CAL.formation_postures).map(([k, v]) => [k, v.sample_minutes])
);
const GAME_STATE: number[] = [
  CAL.game_state_params.lead1_early,
  CAL.game_state_params.lead1_counter_late,
  CAL.game_state_params.trail1_base,
  CAL.game_state_params.trail1_late,
  CAL.game_state_params.lead2plus,
  CAL.game_state_params.trail2plus,
];
const MOMENTUM_WEIGHTS: number[] = [
  CAL.momentum_weights.w_shots_10m,
  CAL.momentum_weights.w_xg_5m_decay,
  CAL.momentum_weights.w_xg_15m_decay,
  CAL.momentum_weights.w_box_shots_15m,
  CAL.momentum_weights.w_field_tilt_15m,
];
const MOMENTUM_SCALE_LIST: number[] = [
  CAL.momentum_scales.shots_10m,
  CAL.momentum_scales.xg_5m_decay,
  CAL.momentum_scales.xg_15m_decay,
  CAL.momentum_scales.box_shots_15m,
  CAL.momentum_scales.field_tilt_15m,
];

// Structural choices of the in-play model (backend/app/engine/inplay_model.py), not fitted numbers
const LATE_START_MINUTE = 65;
const LATE_SPAN_MINUTES = 25;
export const XG_FAST_DECAY_MIN = 5;
const MATRIX_DIM = 11;
const MAX_SCORE_INDEX = MATRIX_DIM - 1;
const COMPACT_GRID_DIM = 6;
const PITCH_LENGTH_M = 105.0;
const PITCH_WIDTH_M = 68.0;
const GOAL_WIDTH_M = 7.32;

const LOG_FACTORIALS: number[] = [0];
{
  let f = 1;
  for (let k = 1; k <= 22; k++) {
    f *= k; // exact in a double up to 22!
    LOG_FACTORIALS[k] = Math.log(f);
  }
}

/** Python's round(x, digits): round half to even on the exact binary value (toFixed rounds exact ties away from 0). */
export function pyRound(x: number, digits = 0): number {
  const r = Number(x.toFixed(digits));
  const scaled = Math.abs(x) * 10 ** digits;
  if (Math.abs(scaled - Math.floor(scaled) - 0.5) > 1e-6) return r;
  const exact = Math.abs(x).toFixed(digits + 25);
  if (exact.slice(-25) !== "5" + "0".repeat(24)) return r;
  const kept = exact.slice(0, -25).replace(/\.$/, "");
  if (Number(kept[kept.length - 1]) % 2 === 1) return r;
  return x < 0 ? -Number(kept) : Number(kept);
}

/** Python's f"{x:.{digits}f}" (which keeps the sign of a negative value that rounds to zero: "-0.0"). */
export function pyFixed(x: number, digits: number): string {
  const s = pyRound(Math.abs(x), digits).toFixed(digits);
  return x < 0 || Object.is(x, -0) ? `-${s}` : s;
}

/** backend momentum.format_minute_label: 65 -> "65'", 93 -> "90+3'". */
export function formatMinuteLabel(minute: number, regularMinutes = 90): string {
  const m = pyRound(minute);
  return m <= regularMinutes ? `${m}'` : `${regularMinutes}+${m - regularMinutes}'`;
}

export interface EngineInputs {
  lambdaHomePre: number;
  lambdaAwayPre: number;
  totalMinutes: number;
  liveStats?: LiveTacticalStats | null;
}

function regulation(eng: EngineInputs): number {
  return Math.max(1, Math.trunc(eng.totalMinutes));
}

// backend inplay_model.remaining_share
export function phiTime(minute: number, totalMinutes = 90, addedTime = 0): number {
  const regEnd = Math.max(1, totalMinutes);
  const extra = Math.max(0, addedTime);
  const fullEnd = regEnd + extra;
  const t = minute;
  if (t >= fullEnd) return 0;
  if (t <= 0) return 1;

  const scale = regEnd / 90;
  const totalWeight = 1 + CAL.stoppage_2h_weight_per_min * (extra / scale);
  let remaining = 0;
  for (let idx = 0; idx < SHARES_5M.length; idx++) {
    const bStart = idx * 5 * scale;
    const bEnd = (idx + 1) * 5 * scale;
    if (t < bEnd) {
      const activeStart = Math.max(t, bStart);
      remaining += (SHARES_5M[idx] / SHARES_5M_TOTAL) * ((bEnd - activeStart) / (bEnd - bStart));
    }
  }
  if (extra > 0 && t < fullEnd) {
    const stoppageStart = Math.max(t, regEnd);
    remaining += CAL.stoppage_2h_weight_per_min * ((fullEnd - stoppageStart) / scale);
  }
  return Math.max(0, Math.min(1, remaining / totalWeight));
}

function phiTimeInterval(start: number, end: number, totalMinutes: number, addedTime: number): number {
  if (end <= start) return 0;
  return Math.max(0, phiTime(start, totalMinutes, addedTime) - phiTime(end, totalMinutes, addedTime));
}

function hasMeaningfulStats(stats: LiveTacticalStats | null | undefined): stats is LiveTacticalStats {
  return !!stats && (stats.home_xg > 0 || stats.away_xg > 0 || stats.home_shots > 0 || stats.away_shots > 0);
}

// backend bayesian_live_stats.live_xg_signal
function liveXgSignal(stats: LiveTacticalStats): [number, number] {
  if (stats.home_xg > 0 || stats.away_xg > 0) return [stats.home_xg, stats.away_xg];
  const a = CAL.shot_count_xg_proxy.per_shot_on_target;
  const b = CAL.shot_count_xg_proxy.per_other_shot;
  return [
    a * stats.home_sot + b * Math.max(0, stats.home_shots - stats.home_sot),
    a * stats.away_sot + b * Math.max(0, stats.away_shots - stats.away_sot),
  ];
}

// backend inplay_model._live_factors (unrounded, as the model uses them)
function liveFactors(
  lambdaHomePre: number,
  lambdaAwayPre: number,
  minute: number,
  stats: LiveTacticalStats | null | undefined,
  totalMinutes = 90,
  addedTime = 0
): { multH: number; multA: number; liveWeight: number } {
  if (!hasMeaningfulStats(stats)) return { multH: 1, multA: 1, liveWeight: 0 };
  const elapsed = 1 - phiTime(minute, totalMinutes, addedTime);
  const [xgH, xgA] = liveXgSignal(stats);
  const diffs = [
    stats.home_shots_10m - stats.away_shots_10m,
    stats.home_xg_5m_decay - stats.away_xg_5m_decay,
    stats.home_xg_15m_decay - stats.away_xg_15m_decay,
    stats.home_box_shots_15m - stats.away_box_shots_15m,
    stats.home_field_tilt_15m !== null ? stats.home_field_tilt_15m - 0.5 : 0,
  ];
  let tilt = 0;
  for (let i = 0; i < diffs.length; i++) tilt += MOMENTUM_WEIGHTS[i] * Math.tanh(diffs[i] / MOMENTUM_SCALE_LIST[i]);
  const logM = (CAL.possession_pace_coef * (stats.home_possession - 50)) / 100 + tilt;
  const k = CAL.bayesian_prior_kappa;
  const lh = Math.max(1e-6, lambdaHomePre);
  const la = Math.max(1e-6, lambdaAwayPre);
  const multH = (lh + k * xgH * Math.exp(logM)) / (1 + k * elapsed) / lh;
  const multA = (la + k * xgA * Math.exp(-logM)) / (1 + k * elapsed) / la;
  return { multH, multA, liveWeight: (k * elapsed) / (1 + k * elapsed) };
}

// backend bayesian_live_stats.compute_bayesian_lambda_multipliers (rounded for display)
export function bayesianMultipliers(
  lambdaHomePre: number,
  lambdaAwayPre: number,
  minute: number,
  stats: LiveTacticalStats | null | undefined,
  totalMinutes = 90,
  addedTime = 0
): { multH: number; multA: number; liveWeight: number } {
  const f = liveFactors(lambdaHomePre, lambdaAwayPre, minute, stats, totalMinutes, addedTime);
  return { multH: pyRound(f.multH, 4), multA: pyRound(f.multA, 4), liveWeight: pyRound(f.liveWeight, 4) };
}

// backend inplay_model._red_card_factors
function redCardFactors(homeReds: number, awayReds: number): [number, number] {
  const rH = Math.max(0, homeReds);
  const rA = Math.max(0, awayReds);
  return [
    Math.exp(-CAL.red_card_beta_self * rH + CAL.red_card_beta_opp * rA),
    Math.exp(-CAL.red_card_beta_self * rA + CAL.red_card_beta_opp * rH),
  ];
}

// backend inplay_model._game_state_factors: exp(effect), late share 0 -> 1 from 65' to 90'
function gameStateFactors(homeGoals: number, awayGoals: number, minute: number): [number, number] {
  const diff = homeGoals - awayGoals;
  if (diff === 0) return [1, 1];
  const gs = GAME_STATE;
  const lr = Math.min(1, Math.max(0, (minute - LATE_START_MINUTE) / LATE_SPAN_MINUTES));
  const lead1 = Math.exp(gs[0] * (1 - lr) + gs[1] * lr);
  const trail1 = Math.exp(gs[2] + gs[3] * lr);
  const lead2 = Math.exp(gs[4] + 0 * lr);
  const trail2 = Math.exp(gs[5] + 0 * lr);
  if (diff === 1) return [lead1, trail1];
  if (diff === -1) return [trail1, lead1];
  if (diff >= 2) return [lead2, trail2];
  return [trail2, lead2];
}

function poissonPmfVector(lam: number, maxGoals: number): number[] {
  const out = Array<number>(maxGoals + 1).fill(0);
  if (lam <= 1e-12) {
    out[0] = 1;
    return out;
  }
  const logLam = Math.log(lam);
  for (let k = 0; k <= maxGoals; k++) out[k] = Math.exp(-lam + k * logLam - LOG_FACTORIALS[k]);
  return out;
}

// backend inplay_model._remaining_goal_grids
function remainingGoalsGrid(lamHome: number, lamAway: number, rhoEffective: number, maxDelta = 22): number[][] {
  const lamH = Math.max(0, lamHome);
  const lamA = Math.max(0, lamAway);
  const pH = poissonPmfVector(lamH, maxDelta);
  const pA = poissonPmfVector(lamA, maxDelta);
  const joint = pH.map((ph) => pA.map((pa) => ph * pa));
  if ((lamH > 1e-12 || lamA > 1e-12) && !(Math.abs(rhoEffective) <= 1e-12)) {
    joint[0][0] *= Math.max(0, 1 - lamH * lamA * rhoEffective);
    joint[0][1] *= Math.max(0, 1 + lamH * rhoEffective);
    joint[1][0] *= Math.max(0, 1 + lamA * rhoEffective);
    joint[1][1] *= Math.max(0, 1 - rhoEffective);
  }
  const total = sum2d(joint);
  if (total > 0) {
    for (const row of joint) for (let j = 0; j < row.length; j++) row[j] /= total;
  } else {
    joint[0][0] = 1;
  }
  return joint;
}

function sum2d(m: number[][]): number {
  let s = 0;
  for (const row of m) for (const v of row) s += v;
  return s;
}

function zeros(n: number): number[][] {
  return Array.from({ length: n }, () => Array<number>(n).fill(0));
}

// backend inplay_model._fold (remaining goals shifted by the current score, 10+ folded into 10)
function buildScoreMatrix(grid: number[][], homeGoals: number, awayGoals: number): number[][] {
  const gH = Math.max(0, homeGoals);
  const gA = Math.max(0, awayGoals);
  const matrix = zeros(MATRIX_DIM);
  for (let di = 0; di < grid.length; di++) {
    const i = Math.min(MAX_SCORE_INDEX, gH + di);
    for (let dj = 0; dj < grid[di].length; dj++) {
      matrix[i][Math.min(MAX_SCORE_INDEX, gA + dj)] += grid[di][dj];
    }
  }
  for (let i = 0; i < Math.min(gH, MATRIX_DIM); i++) matrix[i].fill(0);
  for (let j = 0; j < Math.min(gA, MATRIX_DIM); j++) for (let i = 0; i < MATRIX_DIM; i++) matrix[i][j] = 0;
  const total = sum2d(matrix);
  if (total > 0) {
    for (const row of matrix) for (let j = 0; j < MATRIX_DIM; j++) row[j] /= total;
  } else {
    matrix[Math.min(MAX_SCORE_INDEX, gH)][Math.min(MAX_SCORE_INDEX, gA)] = 1;
  }
  return matrix;
}

// backend inplay_model.temperature_at
function timeBucketTemperature(minute: number, totalMinutes = 90): number {
  const tb = CAL.time_bucket_temperatures;
  const [t0, t1, t2] = [tb.t_0_30, tb.t_30_60, tb.t_60_90p];
  const m = minute / (Math.max(1, totalMinutes) / 90);
  if (m <= 15) return t0;
  if (m <= 45) return t0 + ((m - 15) / 30) * (t1 - t0);
  if (m <= 75) return t1 + ((m - 45) / 30) * (t2 - t1);
  return t2;
}

// backend inplay_model._scaled
function applyTemperature(matrix: number[][], temperature: number): number[][] {
  if (Math.abs(temperature - 1) < 1e-4) return matrix;
  let feasible = 0;
  for (const row of matrix) for (const v of row) if (v > 0) feasible += 1;
  if (feasible <= 1) return matrix;
  const scaled = matrix.map((row) => row.map((v) => (v > 0 ? Math.pow(v, 1 / temperature) : 0)));
  const total = sum2d(scaled);
  if (total <= 0) return matrix;
  for (const row of scaled) for (let j = 0; j < row.length; j++) row[j] /= total;
  return scaled;
}

// backend score_matrix.aggregate_match_probabilities
function aggregateProbabilities(matrix: number[][]): MatchProbabilities {
  let pHome = 0;
  let pDraw = 0;
  let pAway = 0;
  for (let i = 0; i < matrix.length; i++) {
    for (let j = 0; j < matrix.length; j++) {
      if (i > j) pHome += matrix[i][j];
      else if (i === j) pDraw += matrix[i][j];
      else pAway += matrix[i][j];
    }
  }
  const total = pHome + pDraw + pAway;
  if (total > 0 && Math.abs(total - 1) > 1e-12) {
    pHome /= total;
    pDraw /= total;
    pAway /= total;
  }
  const hw = pyRound(pHome, 6);
  const dr = pyRound(pDraw, 6);
  return { home_win: hw, draw: dr, away_win: pyRound(Math.max(0, 1 - hw - dr), 6) };
}

// backend score_matrix.extract_top_exact_scores (descending; numpy's reversed argsort puts the later cell first on a tie)
function topExactScores(matrix: number[][], topK: number): ExactScoreProbability[] {
  const cells: { i: number; j: number; p: number; flat: number }[] = [];
  for (let i = 0; i < MATRIX_DIM; i++) {
    for (let j = 0; j < MATRIX_DIM; j++) cells.push({ i, j, p: matrix[i][j], flat: i * MATRIX_DIM + j });
  }
  cells.sort((a, b) => b.p - a.p || b.flat - a.flat);
  const out: ExactScoreProbability[] = [];
  for (const c of cells.slice(0, topK)) {
    if (c.p <= 0 && out.length > 0) break;
    out.push({
      score: `${c.i === MAX_SCORE_INDEX ? "10+" : c.i}-${c.j === MAX_SCORE_INDEX ? "10+" : c.j}`,
      home_goals: c.i,
      away_goals: c.j,
      probability: pyRound(c.p, 6),
    });
  }
  return out;
}

// backend score_matrix.build_folded_score_grid_6x6
function foldedGrid6x6(matrix: number[][]): number[][] {
  const grid = zeros(COMPACT_GRID_DIM);
  for (let i = 0; i < MATRIX_DIM; i++) {
    for (let j = 0; j < MATRIX_DIM; j++) {
      grid[Math.min(COMPACT_GRID_DIM - 1, i)][Math.min(COMPACT_GRID_DIM - 1, j)] += matrix[i][j];
    }
  }
  const tot = sum2d(grid);
  if (tot > 0) for (const row of grid) for (let j = 0; j < row.length; j++) row[j] /= tot;
  return grid.map((row) => row.map((v) => pyRound(v, 6)));
}

// backend score_matrix.build_scoreline_prediction_summary
function scorelinePrediction(
  matrix: number[][],
  homeGoals: number,
  awayGoals: number,
  lamHome: number,
  lamAway: number,
  elapsedXgHome: number,
  elapsedXgAway: number
): ScorelinePredictionSummary {
  const top5 = topExactScores(matrix, 5);
  return {
    most_likely_score: top5[0] ?? {
      score: `${homeGoals}-${awayGoals}`,
      home_goals: Math.min(MAX_SCORE_INDEX, homeGoals),
      away_goals: Math.min(MAX_SCORE_INDEX, awayGoals),
      probability: 1,
    },
    top_5_scores: top5,
    projected_final_goals: {
      home: pyRound(Math.max(0, homeGoals + lamHome), 2),
      away: pyRound(Math.max(0, awayGoals + lamAway), 2),
    },
    projected_final_xg: {
      home: pyRound(Math.max(0, elapsedXgHome + lamHome), 2),
      away: pyRound(Math.max(0, elapsedXgAway + lamAway), 2),
    },
    score_grid_6x6: foldedGrid6x6(matrix),
    grid_labels: ["0", "1", "2", "3", "4", "5+"],
  };
}

/** backend inplay_model.scenario_matrix: Dixon-Coles on the remaining goals with rho x `intensityShare`, shifted
 * by the current score, temperature-scaled for `minute`. Every final-score matrix the engine serves is built here. */
export function scenarioMatrix(
  lamH: number,
  lamA: number,
  homeGoals: number,
  awayGoals: number,
  intensityShare: number,
  minute: number,
  totalMinutes = 90
): number[][] {
  const grid = remainingGoalsGrid(lamH, lamA, CALIBRATED_RHO * intensityShare);
  return applyTemperature(buildScoreMatrix(grid, homeGoals, awayGoals), timeBucketTemperature(minute, totalMinutes));
}

// backend inplay_model.rates
function remainingExpectedGoals(
  eng: EngineInputs,
  minute: number,
  st: MatchStateSnapshot,
  addedTime: number
): { phi: number; lamH: number; lamA: number; multH: number; multA: number } {
  const total = regulation(eng);
  const phi = phiTime(minute, total, addedTime);
  const { multH, multA } = liveFactors(eng.lambdaHomePre, eng.lambdaAwayPre, minute, eng.liveStats, total, addedTime);
  if (phi <= 0) return { phi: 0, lamH: 0, lamA: 0, multH, multA };
  const [gammaH, gammaA] = redCardFactors(st.home_reds, st.away_reds);
  const [psiH, psiA] = gameStateFactors(st.home_goals, st.away_goals, minute);
  return {
    phi,
    lamH: eng.lambdaHomePre * multH * phi * gammaH * psiH,
    lamA: eng.lambdaAwayPre * multA * phi * gammaA * psiA,
    multH,
    multA,
  };
}

// TrajectoryQueryResult.exact_remaining_xg: the unrounded remaining rates of each query result this engine built
const EXACT_REMAINING_XG = new WeakMap<TrajectoryQueryResult, [number, number]>();

/** (home, away) remaining expected goals as computed (the result's `remaining_xg` is rounded for display). */
export function exactRemainingXg(q: TrajectoryQueryResult): [number, number] {
  return EXACT_REMAINING_XG.get(q) ?? [q.remaining_xg.home, q.remaining_xg.away];
}

/** backend TrajectoryEngine.query with an explicit match state. */
export function trQuery(eng: EngineInputs, minute: number, state: MatchStateSnapshot, addedTime = 0): TrajectoryQueryResult {
  const t = Math.max(0, minute);
  const st: MatchStateSnapshot = {
    home_goals: Math.max(0, Math.trunc(state.home_goals)),
    away_goals: Math.max(0, Math.trunc(state.away_goals)),
    home_reds: Math.max(0, Math.trunc(state.home_reds)),
    away_reds: Math.max(0, Math.trunc(state.away_reds)),
  };
  const { phi, lamH, lamA, multH, multA } = remainingExpectedGoals(eng, t, st, addedTime);
  const matrix = scenarioMatrix(lamH, lamA, st.home_goals, st.away_goals, phi, t, regulation(eng));
  const probabilities = aggregateProbabilities(matrix);
  const top = topExactScores(matrix, 5);

  const stats = eng.liveStats;
  const useStats = !!stats && (stats.home_xg > 0 || stats.away_xg > 0 || t > 0);
  const elapsedH = useStats ? stats.home_xg : (1 - phi) * eng.lambdaHomePre;
  const elapsedA = useStats ? stats.away_xg : (1 - phi) * eng.lambdaAwayPre;

  const result: TrajectoryQueryResult = {
    minute: pyRound(t, 2),
    added_time: Math.max(0, Math.trunc(addedTime)),
    total_minutes: Math.trunc(eng.totalMinutes),
    phi_time: pyRound(phi, 6),
    bayesian_multiplier_home: pyRound(multH, 4),
    bayesian_multiplier_away: pyRound(multA, 4),
    state: st,
    remaining_xg: { home: pyRound(lamH, 4), away: pyRound(lamA, 4) },
    probabilities,
    score_matrix_11x11: matrix.map((row) => row.map((v) => pyRound(v, 6))),
    top_exact_scores: top,
    scoreline_prediction: scorelinePrediction(matrix, st.home_goals, st.away_goals, lamH, lamA, elapsedH, elapsedA),
  };
  EXACT_REMAINING_XG.set(result, [lamH, lamA]);
  return result;
}

/** backend TrajectoryEngine.hold_score_survival_probability: P(no goal by either side in [start, end]). */
export function holdScoreSurvival(
  eng: EngineInputs,
  minuteStart: number,
  minuteEnd: number,
  st: MatchStateSnapshot,
  addedTime = 0
): number {
  if (minuteEnd <= minuteStart) return 1;
  const total = regulation(eng);
  const deltaPhi = phiTimeInterval(minuteStart, minuteEnd, total, addedTime);
  const mid = 0.5 * (minuteStart + minuteEnd);
  const { multH, multA } = liveFactors(eng.lambdaHomePre, eng.lambdaAwayPre, minuteStart, eng.liveStats, total, addedTime);
  const [gammaH, gammaA] = redCardFactors(st.home_reds, st.away_reds);
  const [psiH, psiA] = gameStateFactors(st.home_goals, st.away_goals, mid);
  const dH = eng.lambdaHomePre * multH * deltaPhi * gammaH * psiH;
  const dA = eng.lambdaAwayPre * multA * deltaPhi * gammaA * psiA;
  return pyRound(Math.exp(-(dH + dA)), 6);
}

export interface ShotGeometry {
  xg: number;
  distance_m: number;
  goal_angle_rad: number;
  goal_angle_deg: number;
}

export interface ShotFlags {
  isHeader?: boolean;
  isSetPiece?: boolean;
  isPenalty?: boolean;
  underPressure?: boolean;
}

const RAD_TO_DEG = 180 / Math.PI;

// backend shot_xg_model.compute_shot_geometry_and_xg
export function shotGeometryXg(xNorm: number, yNorm: number, team: TeamSide, flags: ShotFlags = {}): ShotGeometry {
  const cfg = CAL.shot_xg_logistic;
  if (flags.isPenalty) {
    const penAngle = 2 * Math.atan(GOAL_WIDTH_M / 2 / 11.0);
    return {
      xg: pyRound(cfg.penalty_conversion_rate, 4),
      distance_m: 11.0,
      goal_angle_rad: pyRound(penAngle, 4),
      goal_angle_deg: pyRound(RAD_TO_DEG * penAngle, 1),
    };
  }
  const xc = Math.max(0, Math.min(100, xNorm));
  const yc = Math.max(0, Math.min(100, yNorm));
  const dxM = ((team === "home" ? 100 - xc : xc) / 100) * PITCH_LENGTH_M;
  const dyM = (Math.abs(yc - 50) / 100) * PITCH_WIDTH_M;
  const halfGoal = GOAL_WIDTH_M / 2;
  const distanceM = Math.hypot(dxM, dyM);
  // atan2 keeps the right quadrant (angle > 90 degrees) for shots very close to the goal mouth
  const angleRad = Math.atan2(GOAL_WIDTH_M * dxM, dxM * dxM + dyM * dyM - halfGoal * halfGoal);
  const feats = [
    1.0,
    distanceM,
    angleRad,
    distanceM * angleRad,
    flags.isHeader ? 1.0 : 0.0,
    flags.isSetPiece ? 1.0 : 0.0,
    flags.underPressure ? 1.0 : 0.0,
  ];
  let z = 0;
  for (let i = 0; i < Math.min(cfg.weights.length, feats.length); i++) z += cfg.weights[i] * feats[i];
  const prob = z >= 0 ? 1 / (1 + Math.exp(-z)) : Math.exp(z) / (1 + Math.exp(z));
  return {
    xg: pyRound(prob, 4),
    distance_m: pyRound(distanceM, 2),
    goal_angle_rad: pyRound(angleRad, 4),
    goal_angle_deg: pyRound(RAD_TO_DEG * angleRad, 1),
  };
}

// backend strength_model.compute_lambdas_from_season_stats (club_ratings._SeasonStats.pair with no league results)
export function convertSeasonStats(home: TeamSeasonStatsInput, away: TeamSeasonStatsInput): TeamStrengthConvertResponse {
  const sf = CAL.club_prior.season_fallback;
  const [baseH, baseA] = GLOBAL_GOALS;
  const kTeam = sf.k_team;
  const kBase = sf.k_base;
  const mMissing = 0.5 * (baseH + baseA);
  const record = (st: TeamSeasonStatsInput) => ({
    n: st.matches_played,
    gf: st.goals_for ?? st.matches_played * mMissing,
    ga: st.goals_against ?? st.matches_played * mMissing,
  });
  const h = record(home);
  const a = record(away);
  const mh = (0 + kBase * baseH) / (0 + kBase);
  const ma = (0 + kBase * baseA) / (0 + kBase);
  const m = 0.5 * (mh + ma);
  const att = (r: { n: number; gf: number }) => (r.gf + kTeam * m) / (r.n + kTeam) / m;
  const def = (r: { n: number; ga: number }) => (r.ga + kTeam * m) / (r.n + kTeam) / m;
  const lamH = pyRound(mh * att(h) * def(a), 2);
  const lamA = pyRound(ma * att(a) * def(h), 2);

  // the kick-off matrix, exactly as trQuery(0') builds it for these rates
  const matrix = scenarioMatrix(lamH, lamA, 0, 0, 1, 0);
  const top = topExactScores(matrix, 3);
  const best = top[0] ?? null;
  const scVi = best ? ` · Tỉ số dễ xảy ra nhất: ${best.score} (${pyFixed(best.probability * 100, 1)}%)` : "";
  const scEn = best ? ` · #1 Score: ${best.score} (${pyFixed(best.probability * 100, 1)}%)` : "";
  const lam = `λ₀ = (${pyFixed(lamH, 2)}, ${pyFixed(lamA, 2)})`;
  return {
    lambda_home_pre: lamH,
    lambda_away_pre: lamA,
    kickoff_probabilities: aggregateProbabilities(matrix),
    most_likely_score: best,
    top_scores: top,
    rating_summary_vi:
      `Mô hình mùa giải đã hiệu chỉnh (co về trung bình ${kTeam} trận) từ ` +
      `${home.matches_played} & ${away.matches_played} trận: ${lam}${scVi}.`,
    rating_summary_en:
      `Fitted season model (shrunk by ${kTeam} average matches) from ` +
      `${home.matches_played} & ${away.matches_played} MP: ${lam}${scEn}.`,
  };
}

// backend penalty_shootout.compute_markov_penalty_shootout with no squads: both sides kick at the fitted rate
function shootoutWithoutSquads(homeSkill: number): PenaltyShootoutDetail {
  let pmf = [1];
  for (let k = 0; k < 5; k++) {
    const next = Array<number>(pmf.length + 1).fill(0);
    for (let i = 0; i < pmf.length; i++) {
      next[i] += pmf[i] * (1 - CAL.shootout.conversion_rate);
      next[i + 1] += pmf[i] * CAL.shootout.conversion_rate;
    }
    pmf = next;
  }
  const pH = pyRound(homeSkill, 5);
  return {
    home_shootout_win_prob: pH,
    away_shootout_win_prob: pyRound(1 - pH, 5),
    sudden_death_prob: pyRound(
      pmf.reduce((acc, p) => acc + p * p, 0),
      5
    ),
    home_gk_name: "",
    away_gk_name: "",
    home_gk_save_pct: 0.18,
    away_gk_save_pct: 0.18,
    home_takers: [],
    away_takers: [],
    source: "prior_skill_fallback",
  };
}

// backend knockout_engine.evaluate_knockout_qualification (no line-up offline)
export function knockoutQualification(
  q: TrajectoryQueryResult,
  lambdaHomePre: number,
  lambdaAwayPre: number,
  ko: KnockoutConfig,
  totalMinutes = 90
): KnockoutQualificationResult {
  const etFactor = CAL.extra_time_intensity_factor;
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
  for (let i = 0; i < mat.length; i++) {
    for (let j = 0; j < mat[i].length; j++) {
      const d = i + flH - (j + flA);
      if (d > 0) home90 += mat[i][j];
      else if (d === 0) tie90 += mat[i][j];
      else away90 += mat[i][j];
    }
  }
  // a 120-minute match length already covers extra time (see knockout_engine.py); a 90-minute one, stoppage
  // included, does not
  const alreadyInEt = totalMinutes >= 120;
  let homeEt = 0;
  let awayEt = 0;
  let pens = tie90;
  if (!alreadyInEt) {
    // backend inplay_model.extra_time_matrix: extra-time goals alone, temperature-scaled as at the end of regulation
    const [gammaH, gammaA] = redCardFactors(q.state.home_reds, q.state.away_reds);
    const etMat = scenarioMatrix(
      lambdaHomePre * etFactor * gammaH * q.bayesian_multiplier_home,
      lambdaAwayPre * etFactor * gammaA * q.bayesian_multiplier_away,
      0,
      0,
      etFactor,
      90,
      90
    );
    let pHomeEt = 0;
    let pDrawEt = 0;
    let pAwayEt = 0;
    for (let r = 0; r < etMat.length; r++) {
      for (let c = 0; c < etMat.length; c++) {
        if (r > c) pHomeEt += etMat[r][c];
        else if (r === c) pDrawEt += etMat[r][c];
        else pAwayEt += etMat[r][c];
      }
    }
    homeEt = tie90 * pHomeEt;
    awayEt = tie90 * pAwayEt;
    pens = tie90 * pDrawEt;
  }
  const so = shootoutWithoutSquads(ko.home_penalty_skill);
  const homePens = pens * so.home_shootout_win_prob;
  const awayPens = pens * (1 - so.home_shootout_win_prob);
  const totalHome = pyRound(home90 + homeEt + homePens, 6);
  return {
    ...base,
    enabled: true,
    home_qualify_prob: totalHome,
    away_qualify_prob: pyRound(Math.max(0, 1 - totalHome), 6),
    extra_time_prob: pyRound(alreadyInEt ? 0 : tie90, 6),
    penalties_prob: pyRound(pens, 6),
    home_qualify_90: pyRound(home90, 6),
    away_qualify_90: pyRound(away90, 6),
    home_qualify_et: pyRound(homeEt, 6),
    away_qualify_et: pyRound(awayEt, 6),
    home_qualify_pens: pyRound(homePens, 6),
    away_qualify_pens: pyRound(awayPens, 6),
    shootout_detail: so,
  };
}

/** Final-score matrix and 1X2 for given remaining-goal rates (coach lab: posture-scaled rates of a query). */
export function scoreMatrixFromRates(
  lamH: number,
  lamA: number,
  homeGoals: number,
  awayGoals: number,
  intensityShare: number,
  minute: number,
  totalMinutes = 90
): { matrix: number[][]; probabilities: MatchProbabilities } {
  const matrix = scenarioMatrix(lamH, lamA, homeGoals, awayGoals, intensityShare, minute, totalMinutes);
  return { matrix, probabilities: aggregateProbabilities(matrix) };
}

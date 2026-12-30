// Offline mirrors of the dashboard panels built on the engine: the radar (managed_match._compute_radar), the
// Bayesian summary and momentum wave (bayesian_live_stats.py), the WPA leaderboard (wpa_analytics.py) and the
// broadcast desk (broadcast_caster.py). match.ts assembles them as the backend's EvaluatedSnapshot does.
import type {
  BayesianAdjustmentSummary,
  BroadcastCasterDeskResponse,
  CasterTalkingPoint,
  CoachDecisionLabResponse,
  EventTimelineMarker,
  GoalThreatOutlook,
  KnockoutConfig,
  KnockoutQualificationResult,
  LiveTacticalStats,
  MatchRadarSummary,
  MatchStateSnapshot,
  MatchSummary,
  MomentumBarPoint,
  NextGoalSwingPreview,
  PitchZoneMetric,
  PlayerWPAEntry,
  ShotEvent,
  TeamFinishingDiagnostic,
  TeamSide,
  TrajectoryQueryResult,
} from "@/types/match";
import { goalThreat } from "./coach";
import {
  MOMENTUM_SCALES,
  XG_FAST_DECAY_MIN,
  bayesianMultipliers,
  eventMinuteLabel,
  formatMinuteLabel,
  knockoutQualification,
  trQuery,
  type EngineInputs,
} from "./engine";
import { firstMax, pyFixed, pyRound, pySigned } from "./pyformat";
import { xgKnown } from "../xg";

type MatchRates = Pick<MatchSummary, "lambda_home_pre" | "lambda_away_pre" | "total_minutes" | "live_stats">;

/** The engine of a match summary as the backend sends it (What-If runs on the rates and length known now). */
export function engineOf(match: MatchRates): EngineInputs {
  return {
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    totalMinutes: match.total_minutes,
    liveStats: match.live_stats,
  };
}

const ZERO: MatchStateSnapshot = { home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 };

/** backend ManagedMatch._compute_radar (`preClock`: the length and stoppage known at kick-off, `clock_at(0)`). */
export function computeRadar(
  summary: { home_short: string; away_short: string; current_minute: number; knockout: KnockoutConfig },
  eng: EngineInputs,
  q: TrajectoryQueryResult,
  addedTime: number,
  preClock: [number, number]
): MatchRadarSummary {
  const [preTotal, preAdded] = preClock;
  const pre = trQuery({ ...eng, liveStats: null, totalMinutes: preTotal }, 0, ZERO, preAdded);
  const favHome = pre.probabilities.home_win >= pre.probabilities.away_win;
  const favPre = favHome ? pre.probabilities.home_win : pre.probabilities.away_win;
  const favNow = favHome ? q.probabilities.home_win : q.probabilities.away_win;
  const dogNow = favHome ? q.probabilities.away_win : q.probabilities.home_win;
  // % of the pre-match favourite's win probability lost so far
  const upset = favPre > 0 ? pyRound((100 * Math.max(0, favPre - favNow)) / favPre, 1) : 0;
  const tension = goalThreat(eng.totalMinutes, q).next_10m;
  // an average 10 minutes of this match at kick-off (pre-match goals spread over the whole match length)
  const matchLen = eng.totalMinutes + addedTime;
  const avg10 = 1 - Math.exp((-(eng.lambdaHomePre + eng.lambdaAwayPre) * 10) / matchLen);
  const surgeHome = q.bayesian_multiplier_home >= q.bayesian_multiplier_away;
  const surge = pyRound(surgeHome ? q.bayesian_multiplier_home : q.bayesian_multiplier_away, 2);
  const surgeTeam = surgeHome ? summary.home_short : summary.away_short;
  const tags: string[] = [];
  if (summary.knockout.enabled) tags.push(summary.knockout.is_two_leg ? "knockout_2leg" : "knockout");
  if (dogNow > favNow) tags.push("upset_alert");
  if (tension > avg10 && summary.current_minute < matchLen) tags.push("goal_tension");
  if (surge > 1 && (surgeTeam === summary.home_short) !== favHome) tags.push("tactical_surge");
  if (q.state.home_reds > 0 || q.state.away_reds > 0) tags.push("red_card_chaos");
  return {
    upset_score: upset,
    late_goal_tension_10m: pyRound(tension, 4),
    tactical_surge_mult: surge,
    tactical_surge_team: surgeTeam,
    tags,
  };
}

/** backend summarize_bayesian_adjustment. */
export function bayesianSummary(
  lamH: number,
  lamA: number,
  minute: number,
  stats: LiveTacticalStats | null,
  homeTeam: string,
  awayTeam: string,
  totalMinutes: number,
  addedTime: number
): BayesianAdjustmentSummary {
  const { multH, multA, liveWeight } = bayesianMultipliers(lamH, lamA, minute, stats, totalMinutes, addedTime);
  const dh = (multH - 1) * 100;
  const da = (multA - 1) * 100;
  let vi: string;
  let en: string;
  if (liveWeight === 0) {
    vi = "Chưa có số liệu trực tiếp — mô hình giữ nguyên cường độ trước trận.";
    en = "No live statistics yet — the pre-match scoring rates are unchanged.";
  } else if (dh > Math.max(da, 0)) {
    // a feed without xG: the rates come from its shot counts
    const hasXg = stats !== null && (stats.home_xg > 0 || stats.away_xg > 0);
    vi = `${homeTeam} đang ép sân vượt kỳ vọng (${pySigned(dh, 1)}% tốc độ ghi bàn hậu nghiệm) dựa trên ${hasXg ? "xG & áp lực dứt điểm" : "số cú sút"} thực tế.`;
    en = `${homeTeam} are outperforming pre-match priors (${pySigned(dh, 1)}% posterior scoring rate) driven by ${hasXg ? "live xG & shot pressure" : "the live shot counts"}.`;
  } else if (da > Math.max(dh, 0)) {
    vi = `${awayTeam} đang tạo áp lực vượt trội so với kỳ vọng đầu trận (${pySigned(da, 1)}% tốc độ ghi bàn hậu nghiệm).`;
    en = `${awayTeam} are generating superior live threat vs pre-match priors (${pySigned(da, 1)}% posterior rate).`;
  } else {
    vi =
      `Nhịp độ cả hai đội đều biến động (${homeTeam} ${pySigned(dh, 1)}%, ${awayTeam} ${pySigned(da, 1)}%) ` +
      `với trọng số dữ liệu trực tiếp ${pyFixed(liveWeight * 100, 0)}%.`;
    en =
      `Live Bayesian tempo adjusted (${homeTeam} ${pySigned(dh, 1)}%, ${awayTeam} ${pySigned(da, 1)}%) ` +
      `with ${pyFixed(liveWeight * 100, 0)}% in-play evidence weight.`;
  }
  return {
    lambda_home_prior: pyRound(lamH, 3),
    lambda_away_prior: pyRound(lamA, 3),
    lambda_home_posterior: pyRound(lamH * multH, 3),
    lambda_away_posterior: pyRound(lamA * multA, 3),
    multiplier_home: multH,
    multiplier_away: multA,
    live_weight: liveWeight,
    signal_summary_vi: vi,
    signal_summary_en: en,
  };
}

/** backend build_attack_momentum_wave: 100 * tanh(net 5' decayed xG / its spread on the training minutes). */
export function momentumWave(currentMinute: number, shots: readonly ShotEvent[]): MomentumBarPoint[] {
  const endM = Math.max(1, pyRound(currentMinute));
  const net: number[] = Array(endM + 1).fill(0);
  for (const sh of shots) {
    if (sh.minute > currentMinute + 0.5) continue;
    const m = Math.max(1, Math.min(endM, Math.ceil(sh.minute)));
    net[m] += sh.team === "home" ? sh.xg : -sh.xg;
  }
  const bars: MomentumBarPoint[] = [];
  let carry = 0;
  const step = Math.exp(-1 / XG_FAST_DECAY_MIN);
  for (let m = 1; m <= endM; m++) {
    carry = carry * step + net[m];
    bars.push({ minute: m, pressure: pyRound(100 * Math.tanh(carry / MOMENTUM_SCALES.xg_5m_decay), 1) });
  }
  return bars;
}

/** What the WPA leaderboard asks the engine about a shot (backend compute_shot_execution_wpa). */
export interface ShotWpaEngine {
  /** Score and red cards just before `minute` (events at `minute` excluded). */
  stateBefore(minute: number): MatchStateSnapshot;
  /** The engine queried at `minute` with what is known there (match length, stoppage, live statistics). */
  queryAt(minute: number, state: MatchStateSnapshot): TrajectoryQueryResult;
}

/** backend compute_shot_execution_wpa: (execution WPA, goal swing if scored). */
function shotExecutionWpa(eng: ShotWpaEngine, shot: ShotEvent): [number, number] {
  const pre = eng.stateBefore(shot.minute);
  const qNo = eng.queryAt(shot.minute, pre);
  const qGoal = eng.queryAt(shot.minute, {
    ...pre,
    home_goals: pre.home_goals + (shot.team === "home" ? 1 : 0),
    away_goals: pre.away_goals + (shot.team === "away" ? 1 : 0),
  });
  const delta =
    shot.team === "home"
      ? Math.max(0, qGoal.probabilities.home_win - qNo.probabilities.home_win)
      : Math.max(0, qGoal.probabilities.away_win - qNo.probabilities.away_win);
  const exec = shot.outcome === "goal" ? (1 - shot.xg) * delta : -shot.xg * delta;
  return [pyRound(exec, 6), pyRound(delta, 6)];
}

/** backend compute_player_wpa_leaderboard; sets each shot's `wpa_swing` in place (pass copies). */
export function wpaLeaderboard(
  markers: readonly EventTimelineMarker[],
  shots: ShotEvent[],
  regularMinutes: number,
  eng: ShotWpaEngine | null
): [PlayerWPAEntry[], PlayerWPAEntry | null] {
  interface Rec {
    player: string;
    team: TeamSide;
    goals: number;
    red_cards: number;
    shots: number;
    xg: number;
    total_wpa: number;
    peakAbs: number;
    peakMin: number | null;
    peakVi: string;
    peakEn: string;
  }
  const agg = new Map<string, Rec>();
  const ensure = (name: string, team: TeamSide): Rec => {
    const clean = name.trim() || (team === "home" ? "Home Player" : "Away Player");
    const k = `${clean}\u0000${team}`;
    let r = agg.get(k);
    if (!r) {
      r = { player: clean, team, goals: 0, red_cards: 0, shots: 0, xg: 0, total_wpa: 0, peakAbs: -1, peakMin: null, peakVi: "", peakEn: "" };
      agg.set(k, r);
    }
    return r;
  };

  for (const m of markers) {
    const ev = m.event;
    const r = ensure(ev.player, ev.team);
    const sw = ev.team === "home" ? m.home_win_swing : m.away_win_swing;
    r.total_wpa += sw;
    if (ev.type === "goal") r.goals += 1;
    else if (ev.type === "red_card") r.red_cards += 1;
    if (Math.abs(sw) > r.peakAbs) {
      const t = ev.minute + ev.added_minute;
      const lbl = eventMinuteLabel(ev.id, t, regularMinutes);
      const icon = ev.type === "goal" ? "⚽" : "🟥";
      r.peakAbs = Math.abs(sw);
      r.peakMin = t;
      r.peakVi = `${lbl} ${icon} (${pySigned(sw * 100, 1)}% WPA)`;
      r.peakEn = r.peakVi;
    }
  }

  for (const sh of shots) {
    const r = ensure(sh.player, sh.team);
    r.shots += 1;
    r.xg += sh.xg;
    if (eng !== null) {
      const [exec] = shotExecutionWpa(eng, sh);
      sh.wpa_swing = pyRound(exec, 5);
      if (sh.outcome !== "goal") {
        // a goal's whole swing is already counted through its marker; a miss costs -xG x the goal swing
        r.total_wpa += exec;
        if (Math.abs(exec) > r.peakAbs) {
          const lbl = eventMinuteLabel(sh.id, sh.minute, regularMinutes);
          r.peakAbs = Math.abs(exec);
          r.peakMin = sh.minute;
          r.peakVi = `${lbl} bỏ lỡ xG ${pyFixed(sh.xg, 2)} (${pySigned(exec * 100, 1)}% WPA)`;
          r.peakEn = `${lbl} miss xG ${pyFixed(sh.xg, 2)} (${pySigned(exec * 100, 1)}% WPA)`;
        }
      }
    }
  }

  const entries: PlayerWPAEntry[] = [...agg.values()].map((r) => ({
    player: r.player,
    team: r.team,
    goals: r.goals,
    red_cards: r.red_cards,
    shots: r.shots,
    xg: pyRound(r.xg, 2),
    total_wpa: pyRound(r.total_wpa, 5),
    peak_moment_minute: r.peakMin,
    peak_moment_vi: r.peakVi,
    peak_moment_en: r.peakEn,
  }));
  entries.sort((a, b) => b.total_wpa - a.total_wpa || b.xg - a.xg);
  return [entries.slice(0, 12), entries[0] ?? null];
}

/** backend compute_next_goal_swing: Win% (and home Qualify%) if either side scores next right now. */
export function nextGoalSwing(
  eng: EngineInputs,
  q: TrajectoryQueryResult,
  homeTeam: string,
  awayTeam: string,
  ko: KnockoutConfig
): NextGoalSwingPreview {
  const st = q.state;
  const qH = trQuery(eng, q.minute, { ...st, home_goals: st.home_goals + 1 }, q.added_time);
  const qA = trQuery(eng, q.minute, { ...st, away_goals: st.away_goals + 1 }, q.added_time);
  const hSw = pyRound((qH.probabilities.home_win - q.probabilities.home_win) * 100, 1);
  const aSw = pyRound((qA.probabilities.away_win - q.probabilities.away_win) * 100, 1);
  let hqH: number | null = null;
  let hqA: number | null = null;
  if (ko.enabled) {
    hqH = pyRound(knockoutQualification(qH, eng.lambdaHomePre, eng.lambdaAwayPre, ko, eng.totalMinutes).home_qualify_prob, 4);
    hqA = pyRound(knockoutQualification(qA, eng.lambdaHomePre, eng.lambdaAwayPre, ko, eng.totalMinutes).home_qualify_prob, 4);
  }
  let vi: string;
  let en: string;
  if (hqH !== null && hqA !== null) {
    vi =
      `Bàn thắng kế tiếp là bước ngoặt sống còn: Nếu ${homeTeam} ghi bàn, cơ hội đi tiếp vọt lên ` +
      `${pyFixed(hqH * 100, 0)}%; nếu ${awayTeam} lập công, cửa đi tiếp của ${homeTeam} tụt còn ${pyFixed(hqA * 100, 0)}%!`;
    en =
      `The next goal is seismic: if ${homeTeam} strike next, their qualification chances surge to ` +
      `${pyFixed(hqH * 100, 0)}%; if ${awayTeam} score, ${homeTeam}'s qualification chance plummets to ${pyFixed(hqA * 100, 0)}%!`;
  } else {
    vi =
      `Nếu ${homeTeam} ghi bàn tiếp theo → cơ hội thắng nhảy lên ${pyFixed(qH.probabilities.home_win * 100, 1)}% ` +
      `(${pySigned(hSw, 1)}%). Nếu ${awayTeam} lập công → cửa thắng của khách vọt lên ` +
      `${pyFixed(qA.probabilities.away_win * 100, 1)}% (${pySigned(aSw, 1)}%).`;
    en =
      `If ${homeTeam} score next → win probability jumps to ${pyFixed(qH.probabilities.home_win * 100, 1)}% ` +
      `(${pySigned(hSw, 1)}%). If ${awayTeam} strike → away win probability surges to ` +
      `${pyFixed(qA.probabilities.away_win * 100, 1)}% (${pySigned(aSw, 1)}%).`;
  }
  return {
    baseline: q.probabilities,
    if_home_scores: qH.probabilities,
    if_away_scores: qA.probabilities,
    home_goal_swing_pct: hSw,
    away_goal_swing_pct: aSw,
    home_qualify_if_home_scores: hqH,
    home_qualify_if_away_scores: hqA,
    summary_vi: vi,
    summary_en: en,
  };
}

function bestSwapGain(lab: CoachDecisionLabResponse): string {
  if (lab.player_swaps.length === 0) return "—";
  const top = lab.player_swaps[0];
  const gain = top.qualify_delta !== null ? top.qualify_delta : top.win_delta;
  return `${pySigned(gain * 100, 1)}%`;
}

export interface CasterDeskInput {
  matchId: string;
  homeTeam: string;
  awayTeam: string;
  homeShort: string;
  awayShort: string;
  engine: EngineInputs;
  query: TrajectoryQueryResult;
  liveStats: LiveTacticalStats;
  bayesian: BayesianAdjustmentSummary;
  markers: readonly EventTimelineMarker[];
  pitchZones: readonly PitchZoneMetric[];
  homeFinishing: TeamFinishingDiagnostic;
  awayFinishing: TeamFinishingDiagnostic;
  mvp: PlayerWPAEntry | null;
  knockout: KnockoutQualificationResult;
  knockoutConfig: KnockoutConfig;
  goalThreat: GoalThreatOutlook;
  coachLab: CoachDecisionLabResponse;
  /** The final whistle has gone: nothing is said about the next goal or the pressure right now. */
  finished: boolean;
}

/** backend _threat_zone: where a side's shots add up to the most xG; null when no shot of theirs has a position. */
function threatZone(zones: readonly PitchZoneMetric[], side: TeamSide): PitchZoneMetric | null {
  const xg = (z: PitchZoneMetric) => (side === "home" ? z.home_xg : z.away_xg);
  const top = firstMax(zones, xg);
  return top !== undefined && xg(top) > 0 ? top : null;
}

/** backend build_caster_desk. */
export function casterDesk(d: CasterDeskInput): BroadcastCasterDeskResponse {
  const q = d.query;
  const st = q.state;
  const scoreText = `${st.home_goals}–${st.away_goals}`;
  const now = formatMinuteLabel(q.minute, d.engine.totalMinutes);
  const next = nextGoalSwing(d.engine, q, d.homeTeam, d.awayTeam, d.knockoutConfig);
  const ls = d.liveStats;
  const hf = d.homeFinishing;
  const af = d.awayFinishing;
  const gt = d.goalThreat;
  const bay = d.bayesian;
  const ko = d.knockout;
  const pct = (x: number, digits: number) => pyFixed(x * 100, digits);
  const zoneH = threatZone(d.pitchZones, "home");
  const zoneA = threatZone(d.pitchZones, "away");
  const points: CasterTalkingPoint[] = [];

  const sp = q.scoreline_prediction ?? null;
  if (sp !== null) {
    const top3 = sp.top_5_scores
      .slice(0, 3)
      .map((s) => `${s.score} (${pct(s.probability, 1)}%)`)
      .join(", ");
    const ml = sp.most_likely_score;
    const pf = sp.projected_final_goals;
    points.push({
      id: "tp-exact-score",
      category: "scoreline",
      priority: 1,
      badge_vi: "DỰ BÁO TỈ SỐ",
      badge_en: "EXACT SCORELINE",
      headline_vi: `Tỉ số chung cuộc khả dĩ #1: ${ml.score} (${pct(ml.probability, 1)}%) · Bàn thắng kỳ vọng cuối trận ${pyFixed(pf.home, 2)}–${pyFixed(pf.away, 2)}`,
      headline_en: `#1 Most Likely Final Score: ${ml.score} (${pct(ml.probability, 1)}%) · Projected Final Goals ${pyFixed(pf.home, 2)}–${pyFixed(pf.away, 2)}`,
      script_vi: `Theo ma trận Dixon-Coles trực tiếp ở phút ${now}, 3 tỉ số chung cuộc có xác suất cao nhất hiện là ${top3}, với tổng bàn thắng kỳ vọng cả trận ${pyFixed(pf.home, 2)} – ${pyFixed(pf.away, 2)}.`,
      script_en: `At minute ${now}, our live bivariate Dixon-Coles distribution projects the top 3 final scorelines as ${top3}, with expected full-time goals of ${pyFixed(pf.home, 2)} – ${pyFixed(pf.away, 2)}.`,
      metric_highlight: `${ml.score} (${pct(ml.probability, 0)}%)`,
    });
  }

  if (!d.finished) {
    points.push({
      id: "tp-next-goal",
      category: "next_goal",
      priority: 1,
      badge_vi: "BÀN KẾ TIẾP",
      badge_en: "NEXT GOAL CUE",
      headline_vi: `Đòn bẩy bàn tiếp theo ở phút ${now}: ${d.homeShort} +${pyFixed(next.home_goal_swing_pct, 0)}% / ${d.awayShort} +${pyFixed(next.away_goal_swing_pct, 0)}%`,
      headline_en: `Next-goal leverage at ${now}: ${d.homeShort} +${pyFixed(next.home_goal_swing_pct, 0)}% / ${d.awayShort} +${pyFixed(next.away_goal_swing_pct, 0)}%`,
      script_vi: next.summary_vi,
      script_en: next.summary_en,
      metric_highlight: `10' Goal ${pct(gt.next_10m, 0)}%`,
    });
  }

  // the larger of the two sides' changes: a late equaliser may leave the home side's chance almost as it was
  const swing = (m: EventTimelineMarker) => Math.max(Math.abs(m.home_win_swing), Math.abs(m.away_win_swing));
  const biggest = firstMax(d.markers, swing);
  if (biggest !== undefined) {
    const evM = eventMinuteLabel(biggest.event.id, biggest.event.minute + biggest.event.added_minute, d.engine.totalMinutes);
    const actor = biggest.event.player || (biggest.event.team === "home" ? d.homeTeam : d.awayTeam);
    const swingAbs = swing(biggest) * 100;
    const red = biggest.event.type === "red_card";
    const evVi = red ? "thẻ đỏ" : "bàn thắng";
    const evEn = red ? "red card" : "goal";
    points.push({
      id: "tp-turning-point",
      category: "breaking",
      priority: 1,
      badge_vi: "BƯỚC NGOẶT",
      badge_en: "TURNING POINT",
      headline_vi: `Phút ${evM} (${actor}): Bước ngoặt làm xoay chuyển ${pyFixed(swingAbs, 1)}% cán cân trận đấu`,
      headline_en: `${evM} (${actor}): The ${evEn} that swung the match by ${pyFixed(swingAbs, 1)}%`,
      script_vi: `Tình huống ${evVi} của ${actor} ở phút ${evM} là khoảnh khắc lớn nhất tính đến lúc này, tạo cú đảo chiều ${pyFixed(swingAbs, 1)}% xác suất chiến thắng.`,
      script_en: `${actor}'s ${evM} ${evEn} remains the defining moment of the match, triggering a massive ${pyFixed(swingAbs, 1)}% swing in live win probability.`,
      metric_highlight: `Δ ${pyFixed(swingAbs, 1)}%`,
    });
  }

  if (ko.enabled) {
    const agg = ko.is_two_leg ? `${ko.aggregate_home}–${ko.aggregate_away}` : scoreText;
    let penVi = "";
    let penEn = "";
    const sd = ko.shootout_detail;
    if (sd && sd.home_takers.length > 0) {
      penVi = ` Nếu vào luân lưu 5 lượt sút, ${d.homeShort} thắng ${pct(sd.home_shootout_win_prob, 0)}% vs ${d.awayShort} ${pct(sd.away_shootout_win_prob, 0)}%.`;
      penEn = ` In a 5-taker shootout, ${d.homeShort} hold a ${pct(sd.home_shootout_win_prob, 0)}% vs ${pct(sd.away_shootout_win_prob, 0)}% edge.`;
    }
    points.push({
      id: "tp-knockout",
      category: "knockout",
      priority: 1,
      badge_vi: "LOẠI TRỰC TIẾP",
      badge_en: "KNOCKOUT",
      headline_vi: `Tổng tỉ số ${agg}: ${pct(ko.extra_time_prob, 0)}% đá Hiệp phụ · ${pct(ko.penalties_prob, 0)}% Luân lưu`,
      headline_en: `Aggregate ${agg}: ${pct(ko.extra_time_prob, 0)}% Extra Time · ${pct(ko.penalties_prob, 0)}% Penalties`,
      script_vi:
        `Với tổng tỉ số ${agg} ở phút ${now}, mô hình định lượng tính toán ${d.homeTeam} có ` +
        `${pct(ko.home_qualify_prob, 1)}% đi tiếp so với ${pct(ko.away_qualify_prob, 1)}% của ${d.awayTeam}, ` +
        `trong đó khả năng kéo vào hiệp phụ là ${pct(ko.extra_time_prob, 0)}%.${penVi}`,
      script_en:
        `At ${now}, with the tie at ${agg}, ${d.homeTeam} hold a ` +
        `${pct(ko.home_qualify_prob, 1)}% chance to advance vs ${pct(ko.away_qualify_prob, 1)}% for ${d.awayTeam}, ` +
        `with a ${pct(ko.extra_time_prob, 0)}% chance of Extra Time.${penEn}`,
      metric_highlight: `ET ${pct(ko.extra_time_prob, 0)}%`,
    });
  }

  const hasXg = xgKnown(ls, st);
  const xgH = pyFixed(ls.home_xg, 2);
  const xgA = pyFixed(ls.away_xg, 2);
  // nothing to say when the feed has no xG
  if (hasXg) {
    points.push({
      id: "tp-finishing",
      category: "finishing",
      priority: 2,
      badge_vi: "CHẤT LƯỢNG xG",
      badge_en: "xG VS GOALS",
      headline_vi: `xG ${xgH} – ${xgA} | Sắc bén: ${d.homeShort} ${pySigned(hf.finishing_delta, 2)} vs ${d.awayShort} ${pySigned(af.finishing_delta, 2)}`,
      headline_en: `xG ${xgH} – ${xgA} | Finishing: ${d.homeShort} ${pySigned(hf.finishing_delta, 2)} vs ${d.awayShort} ${pySigned(af.finishing_delta, 2)}`,
      script_vi:
        `${d.homeTeam} đã tạo ra ${xgH} xG từ ${ls.home_shots} cú sút ` +
        `(hiệu suất ${pySigned(hf.finishing_delta, 2)}), trong khi ${d.awayTeam} có ${xgA} xG ` +
        `từ ${ls.away_shots} pha dứt điểm (${pySigned(af.finishing_delta, 2)}).`,
      script_en:
        `${d.homeTeam} have produced ${xgH} xG from ${ls.home_shots} shots ` +
        `(${pySigned(hf.finishing_delta, 2)} finishing delta), compared to ${xgA} xG ` +
        `on ${ls.away_shots} shots for ${d.awayTeam} (${pySigned(af.finishing_delta, 2)}).`,
      metric_highlight: `${xgH}–${xgA} xG`,
    });
  }

  if (!d.finished) {
    points.push({
      id: "tp-momentum",
      category: "momentum",
      priority: 2,
      badge_vi: "ÁP LỰC SÂN",
      badge_en: "LIVE PRESSURE",
      headline_vi: `Cường độ thực tế: ${d.homeShort} ×${pyFixed(bay.multiplier_home, 2)} vs ${d.awayShort} ×${pyFixed(bay.multiplier_away, 2)} · Nguy cơ bàn 10' tới ${pct(gt.next_10m, 0)}%`,
      headline_en: `Live Attack Pace: ${d.homeShort} ×${pyFixed(bay.multiplier_home, 2)} vs ${d.awayShort} ×${pyFixed(bay.multiplier_away, 2)} · 10' Goal Threat ${pct(gt.next_10m, 0)}%`,
      script_vi: `${bay.signal_summary_vi} Xác suất có ít nhất 1 bàn trong 10 phút tới đang là ${pct(gt.next_10m, 1)}%.`,
      script_en: `${bay.signal_summary_en} There is a ${pct(gt.next_10m, 1)}% chance of a goal inside the next 10 minutes.`,
      metric_highlight: `×${pyFixed(Math.max(bay.multiplier_home, bay.multiplier_away), 2)}`,
    });
  }

  const lab = d.coachLab;
  // the danger zone only when the feed gives shot positions
  const zoneVi = zoneH ? ` Điểm tấn công nguy hiểm nhất của ${d.homeTeam} đang nằm ở ${zoneH.label_vi.toLowerCase()}.` : "";
  const zoneEn = zoneH ? ` ${d.homeTeam}'s primary shot threat is concentrated in the ${zoneH.label_en.toLowerCase()}.` : "";
  points.push({
    id: "tp-coach-call",
    category: "coach_call",
    priority: 3,
    badge_vi: "GÓC NHÌN HLV",
    badge_en: "COACH CALL",
    headline_vi: lab.headline_call_vi,
    headline_en: lab.headline_call_en,
    script_vi: `Từ góc độ băng ghế chỉ đạo, ${lab.headline_call_vi}${zoneVi}`,
    script_en: `From the touchline, ${lab.headline_call_en}${zoneEn}`,
    metric_highlight: bestSwapGain(lab),
  });

  const mvp = d.mvp;
  if (mvp !== null) {
    const mvpTeam = mvp.team === "home" ? d.homeTeam : d.awayTeam;
    const wpa = pySigned(mvp.total_wpa * 100, 1);
    // a player's shots are only known when the feed lists single shots
    const listed = zoneH !== null || zoneA !== null;
    const shotsVi = listed ? `, ${mvp.shots} cú sút, ${pyFixed(mvp.xg, 2)} xG` : "";
    const shotsEn = listed ? `, ${mvp.shots} shots, ${pyFixed(mvp.xg, 2)} xG` : "";
    points.push({
      id: "tp-mvp",
      category: "mvp",
      priority: 3,
      badge_vi: "CẦU THỦ WPA #1",
      badge_en: "BROADCAST MVP",
      headline_vi: `MVP tác động xác suất: ${mvp.player} (${mvpTeam}) — ${wpa}% WPA`,
      headline_en: `Probability MVP: ${mvp.player} (${mvpTeam}) — ${wpa}% WPA`,
      script_vi: `${mvp.player} đang dẫn đầu chỉ số Win-Probability Added với ${wpa}% (${mvp.goals} bàn${shotsVi}).`,
      script_en: `${mvp.player} leads the match in Win-Probability Added at ${wpa}% (${mvp.goals}G${shotsEn}).`,
      metric_highlight: `${wpa}% WPA`,
    });
  }

  const topSub = lab.substitutions[0];
  const p = q.probabilities;
  const scVi = sp
    ? `- **Dự báo tỉ số chính xác #1**: **${sp.most_likely_score.score}** (${pct(sp.most_likely_score.probability, 1)}%) · Kỳ vọng chung cuộc \`${pyFixed(sp.projected_final_goals.home, 2)} – ${pyFixed(sp.projected_final_goals.away, 2)}\``
    : "";
  const scEn = sp
    ? `- **#1 Exact Scoreline Forecast**: **${sp.most_likely_score.score}** (${pct(sp.most_likely_score.probability, 1)}%) · Projected FT Goals \`${pyFixed(sp.projected_final_goals.home, 2)} – ${pyFixed(sp.projected_final_goals.away, 2)}\``
    : "";
  const mvpWpa = mvp ? pySigned(mvp.total_wpa * 100, 1) : "";

  const xgLine = `${d.homeTeam} \`${xgH} xG\` (${pySigned(hf.finishing_delta, 2)}) vs ${d.awayTeam} \`${xgA} xG\` (${pySigned(af.finishing_delta, 2)})`;

  const briefingVi = [
    `# Báo Cáo Chiến Thuật & Bình Luận Trực Tiếp — ${d.homeTeam} ${scoreText} ${d.awayTeam} (${now})`,
    "",
    "## 1. Dự Báo Tỉ Số & Áp Lực Xác Suất",
    `- **Xác suất kết quả**: ${d.homeTeam} **${pct(p.home_win, 1)}%** · Hòa **${pct(p.draw, 1)}%** · ${d.awayTeam} **${pct(p.away_win, 1)}%**`,
    scVi,
    `- **xG & Dứt điểm**: ${hasXg ? xgLine : "nguồn dữ liệu này không có xG"}`,
    ...(d.finished ? [] : [`- **Nguy cơ có bàn trong 10' tới**: **${pct(gt.next_10m, 1)}%** (${d.homeShort} thủng lưới: ${pct(gt.home_concede_10m, 1)}% · ${d.awayShort} thủng lưới: ${pct(gt.away_concede_10m, 1)}%)`]),
    ...(d.finished ? [] : [`- **Cập nhật Bayesian**: ${bay.signal_summary_vi}`]),
    "",
    "## 2. Khuyến Nghị Cho Huấn Luyện Viên",
    `- **Khuyến nghị HLV**: ${lab.headline_call_vi}`,
    topSub ? `- **Thay người thực tế tốt nhất**: ${topSub.label_vi} (${topSub.summary_vi})` : "- Chưa có đề xuất thay người.",
    `- **Vùng nguy hiểm chủ lực**: ${d.homeTeam} → ${zoneH ? zoneH.label_vi : "không có vị trí cú sút"} | ${d.awayTeam} → ${zoneA ? zoneA.label_vi : "không có vị trí cú sút"}`,
    "",
    "## 3. Điểm Nhấn Cho Bình Luận Viên",
    ...(d.finished ? [] : [`- **Bàn thắng kế tiếp**: ${next.summary_vi}`]),
    mvp ? `- **Cầu thủ MVP (WPA)**: ${mvp.player} (${mvpWpa}% WPA)` : "- Chưa có MVP nổi bật.",
  ].join("\n");
  const briefingEn = [
    `# Live Coaching & Broadcast Tactical Briefing — ${d.homeTeam} ${scoreText} ${d.awayTeam} (${now})`,
    "",
    "## 1. Exact Scoreline & Probability Snapshot",
    `- **Match Outlook**: ${d.homeTeam} **${pct(p.home_win, 1)}%** · Draw **${pct(p.draw, 1)}%** · ${d.awayTeam} **${pct(p.away_win, 1)}%**`,
    scEn,
    `- **xG & Finishing**: ${hasXg ? xgLine : "this feed has no xG"}`,
    ...(d.finished ? [] : [`- **Next-10' Goal Threat**: **${pct(gt.next_10m, 1)}%** (${d.homeShort} concede risk: ${pct(gt.home_concede_10m, 1)}% · ${d.awayShort} concede risk: ${pct(gt.away_concede_10m, 1)}%)`]),
    ...(d.finished ? [] : [`- **Bayesian Tempo Read**: ${bay.signal_summary_en}`]),
    "",
    "## 2. Sideline Coaching Recommendations",
    `- **Coach Call**: ${lab.headline_call_en}`,
    topSub ? `- **Top Roster Sub Swap**: ${topSub.label_en} (${topSub.summary_en})` : "- No substitution lift.",
    `- **Primary Threat Zones**: ${d.homeTeam} → ${zoneH ? zoneH.label_en : "no shot positions"} | ${d.awayTeam} → ${zoneA ? zoneA.label_en : "no shot positions"}`,
    "",
    "## 3. Live Commentary Talking Points",
    ...(d.finished ? [] : [`- **Next-Goal Leverage**: ${next.summary_en}`]),
    mvp ? `- **Broadcast MVP (WPA)**: ${mvp.player} (${mvpWpa}% WPA)` : "- No clear MVP yet.",
  ].join("\n");

  return {
    match_id: d.matchId,
    minute: pyRound(q.minute, 1),
    home_team: d.homeTeam,
    away_team: d.awayTeam,
    home_short: d.homeShort,
    away_short: d.awayShort,
    score_text: scoreText,
    next_goal_swing: next,
    talking_points: points,
    briefing_markdown_vi: briefingVi,
    briefing_markdown_en: briefingEn,
  };
}

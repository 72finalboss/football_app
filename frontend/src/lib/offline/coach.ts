// Offline mirror of backend app/engine/tactical_coach.py: goal-timing threat, pitch zones and finishing, and the
// Coach Lab's real starter -> bench swaps from the line-up.
import type {
  CoachDecisionLabResponse,
  GoalThreatOutlook,
  KnockoutConfig,
  LiveTacticalStats,
  MatchStateSnapshot,
  PitchZoneKey,
  PitchZoneMetric,
  PlayerProfile,
  PlayerSwapRecommendation,
  ShotEvent,
  SubstitutionImpactOption,
  TeamFinishingDiagnostic,
  TeamSide,
  TrajectoryQueryResult,
} from "@/types/match";
import { exactRemainingXg, knockoutQualification, phiTime, scoreMatrixFromRates, type EngineInputs } from "./engine";
import { firstMax, pyFixed, pyRound, pySigned, pySum } from "./pyformat";
import { fatigueFactor } from "./roster";

// Pitch markings (Law 1; StatsBomb 120 x 80 yards; shot x / y are % of length / width)
const PENALTY_AREA_DEPTH_PCT = (18 / 120) * 100;
const GOAL_AREA_Y_PCT: [number, number] = [(30 / 80) * 100, (50 / 80) * 100];
const Z_95 = 1.959964;

/** backend _window_goal_probs: (any goal, home scores, away scores) over [minute, minute + window]. */
function windowGoalProbs(
  totalMinutes: number,
  minute: number,
  addedTime: number,
  lamHRem: number,
  lamARem: number,
  windowMinutes: number
): [number, number, number] {
  const fullEnd = totalMinutes + addedTime;
  if (minute >= fullEnd - 1e-9 || lamHRem + lamARem <= 1e-9) return [0, 0, 0];
  const phiNow = phiTime(minute, totalMinutes, addedTime);
  if (phiNow <= 1e-9) return [0, 0, 0];
  const phiNext = phiTime(Math.min(fullEnd, minute + windowMinutes), totalMinutes, addedTime);
  const frac = Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow));
  const lhW = lamHRem * frac;
  const laW = lamARem * frac;
  return [1 - Math.exp(-(lhW + laW)), 1 - Math.exp(-lhW), 1 - Math.exp(-laW)];
}

/** backend compute_goal_timing_threat (`totalMinutes`: the engine's match length). */
export function goalThreat(totalMinutes: number, q: TrajectoryQueryResult): GoalThreatOutlook {
  const lh = q.remaining_xg.home;
  const la = q.remaining_xg.away;
  const [p5] = windowGoalProbs(totalMinutes, q.minute, q.added_time, lh, la, 5);
  const [p10, p10H, p10A] = windowGoalProbs(totalMinutes, q.minute, q.added_time, lh, la, 10);
  const [p15] = windowGoalProbs(totalMinutes, q.minute, q.added_time, lh, la, 15);
  const totalRem = lh + la;
  const pNoMore = totalRem > 1e-12 ? Math.exp(-totalRem) : 1;
  const pAny = Math.max(0, 1 - pNoMore);
  const m = q.score_matrix_11x11;
  // the result's matrix holds Python floats (sum() compensates); the coach lab's below is numpy (plain addition)
  const homeCs = q.state.away_goals === 0 ? pySum(m.map((row) => row[0])) : 0;
  const awayCs = q.state.home_goals === 0 ? pySum(m[0].slice(0, 11)) : 0;
  return {
    next_5m: pyRound(p5, 4),
    next_10m: pyRound(p10, 4),
    next_15m: pyRound(p15, 4),
    home_concede_10m: pyRound(p10A, 4),
    away_concede_10m: pyRound(p10H, 4),
    next_goal_home: pyRound(totalRem > 1e-12 ? pAny * (lh / totalRem) : 0, 4),
    next_goal_away: pyRound(totalRem > 1e-12 ? pAny * (la / totalRem) : 0, 4),
    no_more_goals: pyRound(pNoMore, 4),
    home_clean_sheet: pyRound(homeCs, 4),
    away_clean_sheet: pyRound(awayCs, 4),
  };
}

function classifyZone(sh: ShotEvent): PitchZoneKey {
  const distX = sh.team === "home" ? 100 - sh.x : sh.x;
  if (distX > PENALTY_AREA_DEPTH_PCT) return "long_range";
  const [lo, hi] = GOAL_AREA_Y_PCT;
  if (lo <= sh.y && sh.y <= hi) return "central_box";
  if (sh.team === "home") return sh.y < lo ? "left_channel" : "right_channel";
  return sh.y < lo ? "right_channel" : "left_channel";
}

/** backend compute_zone_and_finishing_diagnostics. */
export function zonesAndFinishing(
  shots: readonly ShotEvent[],
  stats: LiveTacticalStats,
  st: MatchStateSnapshot
): [PitchZoneMetric[], TeamFinishingDiagnostic, TeamFinishingDiagnostic] {
  const meta: [PitchZoneKey, string, string][] = [
    ["central_box", "Khu Vực Trung Lộ (Vòng Cấm)", "Central Danger Box"],
    ["left_channel", "Hành Lang Trái / Nách Trái", "Left Channel & Half-Space"],
    ["right_channel", "Hành Lang Phải / Nách Phải", "Right Channel & Half-Space"],
    ["long_range", "Sút Xa Ngoài Vòng Cấm", "Long Range (Outside Box)"],
  ];
  const buckets = new Map<PitchZoneKey, { hs: number; as: number; hxg: number; axg: number }>(
    meta.map(([k]) => [k, { hs: 0, as: 0, hxg: 0, axg: 0 }])
  );
  for (const sh of shots) {
    const b = buckets.get(classifyZone(sh))!;
    if (sh.team === "home") {
      b.hs += 1;
      b.hxg += sh.xg;
    } else {
      b.as += 1;
      b.axg += sh.xg;
    }
  }
  const totH = pySum([...buckets.values()].map((b) => b.hxg));
  const totA = pySum([...buckets.values()].map((b) => b.axg));
  const zones: PitchZoneMetric[] = meta.map(([zone, label_vi, label_en]) => {
    const b = buckets.get(zone)!;
    return {
      zone,
      label_vi,
      label_en,
      home_shots: b.hs,
      away_shots: b.as,
      home_xg: pyRound(b.hxg, 2),
      away_xg: pyRound(b.axg, 2),
      home_share_pct: totH > 1e-6 ? pyRound((b.hxg / totH) * 100, 1) : 0,
      away_share_pct: totA > 1e-6 ? pyRound((b.axg / totA) * 100, 1) : 0,
    };
  });

  const diag = (side: TeamSide): TeamFinishingDiagnostic => {
    const isHome = side === "home";
    const goals = isHome ? st.home_goals : st.away_goals;
    const xg = isHome ? stats.home_xg : stats.away_xg;
    const shCnt = isHome ? stats.home_shots : stats.away_shots;
    const delta = pyRound(goals - xg, 2);
    // sampling SD of goals given the shots taken; outside the 95% band = finishing beyond chance
    const sideXg = shots.filter((s) => s.team === side).map((s) => s.xg);
    const sd = sideXg.length > 0 ? Math.sqrt(pySum(sideXg.map((x) => x * (1 - x)))) : Math.sqrt(Math.max(xg, 0));
    const primary = firstMax(zones, (z) => (isHome ? z.home_xg : z.away_xg))!;
    const hasShots = (isHome ? primary.home_xg : primary.away_xg) > 0;
    let vVi = "Hiệu suất dứt điểm trong biên dao động ngẫu nhiên của xG (95%)";
    let vEn = "Finishing within normal xG variance (95% band)";
    if (sd > 0 && delta >= Z_95 * sd) {
      vVi = `Dứt điểm cực sắc bén (+${pyFixed(delta, 2)} bàn so với xG)`;
      vEn = `Clinical finishing (+${pyFixed(delta, 2)} goals above xG)`;
    } else if (sd > 0 && delta <= -Z_95 * sd) {
      vVi = `Phung phí cơ hội (${pyFixed(delta, 2)} bàn so với xG) — cần chỉnh thước ngắm`;
      vEn = `Wasteful finishing (${pyFixed(delta, 2)} goals vs xG) — creating but missing`;
    }
    return {
      team: side,
      goals,
      xg: pyRound(xg, 2),
      finishing_delta: delta,
      shots: shCnt,
      sot: isHome ? stats.home_sot : stats.away_sot,
      xg_per_shot: shCnt > 0 ? pyRound(xg / shCnt, 2) : 0,
      primary_zone_vi: hasShots ? primary.label_vi : "Chưa có cú sút",
      primary_zone_en: hasShots ? primary.label_en : "No shots yet",
      verdict_vi: vVi,
      verdict_en: vEn,
    };
  };
  return [zones, diag("home"), diag("away")];
}

/** backend _evaluate_modified_rates: (win, draw, loss, clean sheet, concede in 10', qualify) for the focus side
 * with its remaining scoring rate x `attackMult` and the opponent's x `defenseMult`. */
function evaluateModifiedRates(
  eng: EngineInputs,
  baseQ: TrajectoryQueryResult,
  focusSide: TeamSide,
  attackMult: number,
  defenseMult: number,
  ko: KnockoutConfig,
  rosterOverride: readonly PlayerProfile[] | null,
  shootoutWinner: TeamSide | null
): [number, number, number, number, number, number | null] {
  const [remH, remA] = exactRemainingXg(baseQ);
  const lh = focusSide === "home" ? remH * attackMult : remH * defenseMult;
  const la = focusSide === "home" ? remA * defenseMult : remA * attackMult;
  const st = baseQ.state;
  const { matrix, probabilities: p } = scoreMatrixFromRates(
    lh,
    la,
    st.home_goals,
    st.away_goals,
    baseQ.phi_time,
    baseQ.minute,
    eng.totalMinutes
  );
  const [, p10H, p10A] = windowGoalProbs(eng.totalMinutes, baseQ.minute, baseQ.added_time, lh, la, 10);
  let cs = 0;
  if (focusSide === "home") {
    if (st.away_goals === 0) for (let i = 0; i < 11; i++) cs += matrix[i][0];
  } else if (st.home_goals === 0) for (let j = 0; j < 11; j++) cs += matrix[0][j];
  const winP = focusSide === "home" ? p.home_win : p.away_win;
  const lossP = focusSide === "home" ? p.away_win : p.home_win;
  const concede10 = focusSide === "home" ? p10A : p10H;

  let qual: number | null = null;
  if (ko.enabled) {
    const sim: TrajectoryQueryResult = {
      ...baseQ,
      remaining_xg: { home: lh, away: la },
      probabilities: p,
      score_matrix_11x11: matrix,
      top_exact_scores: [],
    };
    const res = knockoutQualification(
      sim,
      eng.lambdaHomePre * (focusSide === "home" ? attackMult : defenseMult),
      eng.lambdaAwayPre * (focusSide === "home" ? defenseMult : attackMult),
      ko,
      eng.totalMinutes,
      rosterOverride,
      null,
      shootoutWinner
    );
    qual = focusSide === "home" ? res.home_qualify_prob : res.away_qualify_prob;
  }
  return [winP, p.draw, lossP, cs, concede10, qual];
}

/** backend compute_player_swap_multipliers: (attack mult, defense mult, starter fatigue %). */
export function swapMultipliers(
  starterOut: PlayerProfile,
  subIn: PlayerProfile,
  teamOnPitch: readonly PlayerProfile[]
): [number, number, number] {
  const fat = fatigueFactor(starterOut.minutes_played);
  const fatPct = pyRound((1 - fat) * 100, 1);
  const inv = (p: PlayerProfile) => p.xg_per90 + p.xa_per90;
  const teamTotal = pySum(teamOnPitch.map((p) => inv(p) * fatigueFactor(p.minutes_played)));
  if (teamTotal <= 0) return [1, 1, fatPct];
  return [pyRound(1 + (inv(subIn) - inv(starterOut) * fat) / teamTotal, 4), 1, fatPct];
}

/** backend simulate_single_player_swap. */
export function simulateSwap(
  eng: EngineInputs,
  baseQ: TrajectoryQueryResult,
  focusSide: TeamSide,
  starterOut: PlayerProfile,
  subIn: PlayerProfile,
  ko: KnockoutConfig,
  fullRoster: readonly PlayerProfile[] | null,
  shootoutWinner: TeamSide | null
): PlayerSwapRecommendation {
  const [baseWin, , , , baseC10, baseQual] = evaluateModifiedRates(eng, baseQ, focusSide, 1, 1, ko, fullRoster, shootoutWinner);
  const onPitch = (fullRoster ?? []).filter((p) => p.team === focusSide && p.is_on_pitch);
  const [attM, defM, fatPct] = swapMultipliers(starterOut, subIn, onPitch.length > 0 ? onPitch : [starterOut]);

  // the shoot-out takers follow the substitution
  const swapped =
    fullRoster && fullRoster.length > 0
      ? fullRoster.map((p) =>
          p.player_id === starterOut.player_id
            ? { ...p, is_on_pitch: false }
            : p.player_id === subIn.player_id
              ? { ...p, is_on_pitch: true }
              : p
        )
      : null;
  const [w, , , , c10, qp] = evaluateModifiedRates(eng, baseQ, focusSide, attM, defM, ko, swapped, shootoutWinner);
  const remOwn = focusSide === "home" ? baseQ.remaining_xg.home : baseQ.remaining_xg.away;
  const remOpp = focusSide === "home" ? baseQ.remaining_xg.away : baseQ.remaining_xg.home;
  const attPct = pyRound((attM - 1) * 100, 1);
  const defPct = pyRound((defM - 1) * 100, 1);
  const fatVi = fatPct >= 2 ? `, thể lực giảm ${pyFixed(fatPct, 0)}%` : "";
  const fatEn = fatPct >= 2 ? `, -${pyFixed(fatPct, 0)}% fatigue` : "";
  const mins = pyRound(starterOut.minutes_played);
  const subStats = `${pyFixed(subIn.xg_per90, 2)} xG/90 · ${pyFixed(subIn.xa_per90, 2)} xA/90`;
  return {
    swap_id: `${starterOut.player_id}__to__${subIn.player_id}`,
    starter_out: starterOut,
    sub_in: subIn,
    starter_fatigue_pct: fatPct,
    attack_mult: attM,
    defense_mult: defM,
    attack_delta_pct: attPct,
    defense_delta_pct: defPct,
    win_prob: pyRound(w, 4),
    win_delta: pyRound(w - baseWin, 4),
    concede_10m_delta: pyRound(c10 - baseC10, 4),
    qualify_delta: qp !== null && baseQual !== null ? pyRound(qp - baseQual, 4) : null,
    projected_goals_delta: pyRound(remOwn * (attM - 1) - remOpp * (defM - 1), 3),
    rationale_vi:
      `Rút ${starterOut.name} (${positionText(starterOut)}, ${mins}'${fatVi}) → ` +
      `Tung ${subIn.name} (${positionText(subIn)}, ${subStats}): ` +
      `Công ${pySigned(attPct, 1)}%, Thủ đối phương ${pySigned(defPct, 1)}%.`,
    rationale_en:
      `Off ${starterOut.name} (${positionText(starterOut)}, ${mins}'${fatEn}) → ` +
      `On ${subIn.name} (${positionText(subIn)}, ${subStats}): ` +
      `Attack ${pySigned(attPct, 1)}%, Opp Threat ${pySigned(defPct, 1)}%.`,
  };
}

/** A player's position, "?" when the source does not give it. */
export function positionText(p: PlayerProfile): string {
  return p.position_known === false ? "?" : p.position;
}

function coachCall(
  focusTeam: string,
  top: readonly PlayerSwapRecommendation[],
  ko: KnockoutConfig,
  baseQual: number | null,
  hasLineUp: boolean,
  bench: readonly PlayerProfile[],
  limitReached: number | null
): [string, string] {
  if (hasLineUp && limitReached !== null) {
    return [
      `${focusTeam} đã dùng hết ${limitReached} quyền thay người.`,
      `${focusTeam} have used all ${limitReached} substitutions.`,
    ];
  }
  if (hasLineUp && bench.length === 0) {
    return [
      `Danh sách đội hình không còn dự bị nào chưa vào sân của ${focusTeam}: không có phương án thay người để so sánh.`,
      `The line-up lists no unused substitute for ${focusTeam}: no substitution to weigh.`,
    ];
  }
  if (hasLineUp && top.length === 0) {
    return [
      `Nguồn dữ liệu không cho biết vị trí của các cầu thủ dự bị ${focusTeam}: không gợi ý được phương án thay người.`,
      `The line-up does not say where ${focusTeam}'s substitutes play: no substitution to suggest.`,
    ];
  }
  if (top.length === 0) {
    return [
      `Chưa có đội hình từ nguồn dữ liệu cho ${focusTeam}: không có phương án thay người để so sánh.`,
      `No line-up from the feed for ${focusTeam}: no substitution to weigh.`,
    ];
  }
  const best = top[0];
  const knockout = ko.enabled && best.qualify_delta !== null && baseQual !== null;
  const gain = knockout && best.qualify_delta !== null ? best.qualify_delta : best.win_delta;
  if (gain <= 0) {
    const [whatVi, whatEn] = knockout ? ["xác suất đi tiếp", "chance to qualify"] : ["xác suất thắng", "win chance"];
    return [
      `Khuyến nghị cho HLV ${focusTeam}: chưa có thay người nào tăng ${whatVi}.`,
      `Coach call for ${focusTeam}: no substitution raises the ${whatEn}.`,
    ];
  }
  const swapVi = `${best.sub_in.name} thay ${best.starter_out.name}`;
  const swapEn = `${best.sub_in.name} for ${best.starter_out.name}`;
  const g = pySigned(gain * 100, 1);
  if (knockout && baseQual !== null) {
    const qual = pyFixed((baseQual + gain) * 100, 1);
    return [
      `Khuyến nghị cho HLV ${focusTeam}: ${swapVi} → xác suất đi tiếp ${qual}% (${g}%).`,
      `Coach call for ${focusTeam}: ${swapEn} → ${qual}% to qualify (${g}%).`,
    ];
  }
  const win = pyFixed(best.win_prob * 100, 1);
  return [
    `Khuyến nghị cho HLV ${focusTeam}: ${swapVi} → xác suất thắng ${win}% (${g}%).`,
    `Coach call for ${focusTeam}: ${swapEn} → ${win}% win (${g}%).`,
  ];
}

export interface CoachLabInput {
  matchId: string;
  engine: EngineInputs;
  query: TrajectoryQueryResult;
  homeTeam: string;
  awayTeam: string;
  knockout: KnockoutConfig;
  /** The line-up at the current minute (`activeRosterAt`); empty when the source has none. */
  roster: readonly PlayerProfile[];
  /** The side that won the shoot-out, once it is over. */
  shootoutWinner: TeamSide | null;
}

/** backend max_substitutions: five in 90 minutes, one more in extra time. */
function maxSubstitutions(minute: number, totalMinutes: number): number {
  return 5 + (totalMinutes > 90 && minute > 90 ? 1 : 0);
}

/** backend evaluate_coach_decision_lab: the line-up's real starter -> bench swaps for `focusSide`. */
export function coachLab(input: CoachLabInput, focusSide: TeamSide = "home"): CoachDecisionLabResponse {
  const { engine: eng, query: q, knockout: ko, shootoutWinner } = input;
  const focusTeam = focusSide === "home" ? input.homeTeam : input.awayTeam;
  const oppTeam = focusSide === "home" ? input.awayTeam : input.homeTeam;
  // no line-up from the feed -> no player-level options (no invented squad)
  const roster = input.roster.some((p) => p.team === focusSide) ? input.roster : [];
  const [baseWin, baseDraw, baseLoss, , , baseQual] = evaluateModifiedRates(eng, q, focusSide, 1, 1, ko, roster, shootoutWinner);

  const onPitch = roster.filter((p) => p.team === focusSide && p.is_on_pitch);
  // only players who can still come on (Law 3): nobody who has gone off, and nobody once the substitutions are used
  const cameOn = roster.filter((p) => p.team === focusSide && !p.is_starter && (p.is_on_pitch || p.minutes_played > 0)).length;
  const limit = maxSubstitutions(q.minute, eng.totalMinutes);
  const bench =
    cameOn < limit
      ? roster.filter((p) => p.team === focusSide && !p.is_on_pitch && !p.is_starter && p.minutes_played <= 0)
      : [];
  const outStarters = onPitch.filter((p) => p.position !== "GK");
  const starters = outStarters.length > 0 ? outStarters : onPitch;
  // suggested: outfield players only, so nobody whose position the source does not give (they may be a goalkeeper)
  const subs = bench.filter((p) => p.position_known !== false && p.position !== "GK");

  const candidates: PlayerSwapRecommendation[] = [];
  for (const out of starters) for (const inn of subs) candidates.push(simulateSwap(eng, q, focusSide, out, inn, ko, roster, shootoutWinner));
  const sortKey = (s: PlayerSwapRecommendation) => (ko.enabled && s.qualify_delta !== null ? s.qualify_delta : s.win_delta);
  candidates.sort((a, b) => sortKey(b) - sortKey(a) || b.projected_goals_delta - a.projected_goals_delta);

  // a diverse top 5 (not the same bench player five times unless the bench is small)
  const top: PlayerSwapRecommendation[] = [];
  const used = new Set<string>();
  for (const sw of candidates) {
    if (!used.has(sw.sub_in.player_id) || subs.length < 5) {
      top.push(sw);
      used.add(sw.sub_in.player_id);
      if (top.length === 5) break;
    }
  }
  if (top.length < 5) {
    for (const sw of candidates) {
      if (!top.some((x) => x.swap_id === sw.swap_id)) {
        top.push(sw);
        if (top.length === 5) break;
      }
    }
  }

  const substitutions: SubstitutionImpactOption[] = top.map((sw) => ({
    sub_key: sw.swap_id,
    label_vi: `${sw.sub_in.name} thay ${sw.starter_out.name}`,
    label_en: `${sw.sub_in.name} for ${sw.starter_out.name}`,
    role_tag: `${positionText(sw.starter_out)}→${sw.sub_in.position} · ATT ${pySigned(sw.attack_delta_pct, 0)}% · OPP ${pySigned(sw.defense_delta_pct, 0)}%`,
    attack_delta_pct: pyRound(sw.attack_delta_pct),
    defense_delta_pct: pyRound(sw.defense_delta_pct),
    win_prob: sw.win_prob,
    win_delta: sw.win_delta,
    concede_10m_delta: sw.concede_10m_delta,
    qualify_delta: sw.qualify_delta,
    summary_vi: sw.rationale_vi,
    summary_en: sw.rationale_en,
  }));
  const [callVi, callEn] = coachCall(focusTeam, top, ko, baseQual, onPitch.length > 0, bench, cameOn >= limit ? limit : null);
  return {
    match_id: input.matchId,
    minute: pyRound(q.minute, 1),
    focus_side: focusSide,
    focus_team: focusTeam,
    opponent_team: oppTeam,
    baseline_win_prob: pyRound(baseWin, 4),
    baseline_draw_prob: pyRound(baseDraw, 4),
    baseline_loss_prob: pyRound(baseLoss, 4),
    baseline_qualify_prob: baseQual !== null ? pyRound(baseQual, 4) : null,
    headline_call_vi: callVi,
    headline_call_en: callEn,
    substitutions,
    player_swaps: top,
    on_pitch_roster: onPitch,
    bench_roster: bench,
  };
}

// Offline versions of the dashboard panels built on the engine: goal threat & radar (backend tactical_coach /
// live_feed_ingestor._compute_radar), analytics, coach lab and broadcast desk (no line-up offline).
import type {
  BroadcastCasterDeskResponse,
  CasterTalkingPoint,
  CoachDecisionLabResponse,
  EventTimelineMarker,
  GoalThreatOutlook,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchRadarSummary,
  MatchStateSnapshot,
  MatchSummary,
  MomentumBarPoint,
  PitchZoneKey,
  PitchZoneMetric,
  PivotMinutePoint,
  PlayerProfile,
  PlayerWPAEntry,
  PostureKey,
  ShotEvent,
  TacticalPostureOption,
  TeamFinishingDiagnostic,
  TeamSide,
  TrajectoryQueryResult,
} from "@/types/match";
import {
  MOMENTUM_SCALES,
  POSTURE_MULTS,
  POSTURE_SAMPLE_MINUTES,
  XG_FAST_DECAY_MIN,
  bayesianMultipliers,
  clockAt,
  exactRemainingXg,
  knockoutQualification,
  phiTime,
  pyRound,
  scoreMatrixFromRates,
  trQuery,
  type EngineInputs,
} from "./engine";

// Pitch markings (Law 1; StatsBomb 120 x 80 yards; shot x / y are % of length / width)
const PENALTY_AREA_DEPTH_PCT = (18 / 120) * 100;
const GOAL_AREA_Y_PCT: [number, number] = [(30 / 80) * 100, (50 / 80) * 100];
const Z_95 = 1.959964;

type MatchRates = Pick<MatchSummary, "lambda_home_pre" | "lambda_away_pre" | "total_minutes" | "live_stats">;

export function engineOf(match: MatchRates): EngineInputs {
  return {
    lambdaHomePre: match.lambda_home_pre,
    lambdaAwayPre: match.lambda_away_pre,
    totalMinutes: match.total_minutes,
    liveStats: match.live_stats,
  };
}

// backend tactical_coach._window_goal_probs: (any goal, home scores, away scores) over [t, t + window]
function windowGoalProbs(
  totalMinutes: number,
  q: TrajectoryQueryResult,
  windowMinutes: number
): [number, number, number] {
  const fullEnd = totalMinutes + q.added_time;
  const lh = q.remaining_xg.home;
  const la = q.remaining_xg.away;
  if (q.minute >= fullEnd - 1e-9 || lh + la <= 1e-9) return [0, 0, 0];
  const phiNow = phiTime(q.minute, totalMinutes, q.added_time);
  if (phiNow <= 1e-9) return [0, 0, 0];
  const phiNext = phiTime(Math.min(fullEnd, q.minute + windowMinutes), totalMinutes, q.added_time);
  const frac = Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow));
  const lhW = lh * frac;
  const laW = la * frac;
  return [1 - Math.exp(-(lhW + laW)), 1 - Math.exp(-lhW), 1 - Math.exp(-laW)];
}

// backend tactical_coach.compute_goal_timing_threat
function goalThreat(totalMinutes: number, q: TrajectoryQueryResult): GoalThreatOutlook {
  const [p5] = windowGoalProbs(totalMinutes, q, 5);
  const [p10, p10H, p10A] = windowGoalProbs(totalMinutes, q, 10);
  const [p15] = windowGoalProbs(totalMinutes, q, 15);
  const lh = q.remaining_xg.home;
  const la = q.remaining_xg.away;
  const totalRem = lh + la;
  const pNoMore = totalRem > 1e-12 ? Math.exp(-totalRem) : 1;
  const pAny = Math.max(0, 1 - pNoMore);
  const m = q.score_matrix_11x11;
  let homeCs = 0;
  let awayCs = 0;
  if (q.state.away_goals === 0) for (let i = 0; i < 11; i++) homeCs += m[i][0];
  if (q.state.home_goals === 0) for (let j = 0; j < 11; j++) awayCs += m[0][j];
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

// backend live_feed_ingestor.ManagedMatch._compute_radar
export function computeRadar(
  summary: Pick<
    MatchSummary,
    "mode" | "home_short" | "away_short" | "current_minute" | "total_minutes" | "added_time" | "knockout"
  >,
  eng: EngineInputs,
  q: TrajectoryQueryResult
): MatchRadarSummary {
  const zero: MatchStateSnapshot = { home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 };
  const [preTotal, preAdded] = clockAt(summary, 0);
  const pre = trQuery({ ...eng, liveStats: null, totalMinutes: preTotal }, 0, zero, preAdded);
  const favHome = pre.probabilities.home_win >= pre.probabilities.away_win;
  const favPre = favHome ? pre.probabilities.home_win : pre.probabilities.away_win;
  const favNow = favHome ? q.probabilities.home_win : q.probabilities.away_win;
  const dogNow = favHome ? q.probabilities.away_win : q.probabilities.home_win;
  const upset = favPre > 0 ? pyRound((100 * Math.max(0, favPre - favNow)) / favPre, 1) : 0;
  const tension = goalThreat(summary.total_minutes, q).next_10m;
  const matchLen = summary.total_minutes + summary.added_time;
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

function classifyZone(sh: ShotEvent): PitchZoneKey {
  const distX = sh.team === "home" ? 100 - sh.x : sh.x;
  if (distX > PENALTY_AREA_DEPTH_PCT) return "long_range";
  const [lo, hi] = GOAL_AREA_Y_PCT;
  if (sh.y >= lo && sh.y <= hi) return "central_box";
  if (sh.team === "home") return sh.y < lo ? "left_channel" : "right_channel";
  return sh.y < lo ? "right_channel" : "left_channel";
}

function zonesAndFinishing(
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

export function buildAnalytics(
  match: MatchSummary,
  markers: EventTimelineMarker[],
  q: TrajectoryQueryResult,
  allShots: ShotEvent[]
): MatchAnalyticsResponse {
  const shots = allShots.filter((s) => s.minute <= match.current_minute + 0.5);
  const { multH, multA, liveWeight } = bayesianMultipliers(
    match.lambda_home_pre,
    match.lambda_away_pre,
    match.current_minute,
    match.live_stats,
    match.total_minutes,
    match.added_time
  );

  // Momentum chart (backend build_attack_momentum_wave): 100 * tanh(net decayed xG / its spread on training minutes)
  const wave: MomentumBarPoint[] = [];
  const endM = Math.max(1, pyRound(match.current_minute));
  const netByMin: number[] = Array(endM + 1).fill(0);
  for (const sh of shots) {
    const mm = Math.max(1, Math.min(endM, Math.ceil(sh.minute)));
    netByMin[mm] += sh.team === "home" ? sh.xg : -sh.xg;
  }
  let carry = 0;
  const step = Math.exp(-1 / XG_FAST_DECAY_MIN);
  for (let m = 1; m <= endM; m++) {
    carry = carry * step + netByMin[m];
    wave.push({ minute: m, pressure: pyRound(100 * Math.tanh(carry / MOMENTUM_SCALES.xg_5m_decay), 1) });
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
  for (const sh of shots) {
    const e = entryFor(sh.player, sh.team);
    e.shots += 1;
    e.xg += sh.xg;
  }
  const board: PlayerWPAEntry[] = [...agg.values()]
    .map(({ peakAbs: _peak, ...rest }) => ({ ...rest, xg: Number(rest.xg.toFixed(2)), total_wpa: Number(rest.total_wpa.toFixed(4)) }))
    .sort((a, b) => b.total_wpa - a.total_wpa);

  // No line-up offline: no player-level features (the shoot-out uses the fitted average kick)
  const roster: PlayerProfile[] = [];
  const ko = knockoutQualification(q, match.lambda_home_pre, match.lambda_away_pre, match.knockout, match.total_minutes);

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

  const { pitch_zones, home_finishing, away_finishing } = zonesAndFinishing(shots, match.live_stats, q.state);

  return {
    match_id: match.match_id,
    minute: match.current_minute,
    live_stats: match.live_stats,
    bayesian: {
      lambda_home_prior: match.lambda_home_pre,
      lambda_away_prior: match.lambda_away_pre,
      lambda_home_posterior: pyRound(match.lambda_home_pre * multH, 3),
      lambda_away_posterior: pyRound(match.lambda_away_pre * multA, 3),
      multiplier_home: multH,
      multiplier_away: multA,
      live_weight: liveWeight,
      signal_summary_vi: sigVi,
      signal_summary_en: sigEn,
    },
    goal_threat: goalThreat(match.total_minutes, q),
    momentum_wave: wave,
    shots,
    pitch_zones,
    home_finishing,
    away_finishing,
    wpa_leaderboard: board,
    mvp: board[0] ?? null,
    knockout: ko,
    roster,
  };
}

// Mirror of backend app/engine/tactical_coach.evaluate_coach_decision_lab (no line-up offline -> no swaps)
export function buildCoachLab(
  match: MatchSummary,
  query: TrajectoryQueryResult,
  focusSide: TeamSide = "home"
): CoachDecisionLabResponse {
  const focusTeam = focusSide === "home" ? match.home_team : match.away_team;
  const oppTeam = focusSide === "home" ? match.away_team : match.home_team;
  const ko = match.knockout;
  const eng = engineOf(match);

  const evalAt = (qBase: TrajectoryQueryResult, attM: number, defM: number) => {
    const [remH, remA] = exactRemainingXg(qBase);
    const lh = remH * (focusSide === "home" ? attM : defM);
    const la = remA * (focusSide === "home" ? defM : attM);
    const st = qBase.state;
    const { matrix: mat, probabilities: p } = scoreMatrixFromRates(
      lh,
      la,
      st.home_goals,
      st.away_goals,
      qBase.phi_time,
      qBase.minute,
      match.total_minutes
    );
    const phiNow = phiTime(qBase.minute, match.total_minutes, match.added_time);
    const phiNext = phiTime(Math.min(match.total_minutes + match.added_time, qBase.minute + 10), match.total_minutes, match.added_time);
    const frac = phiNow > 1e-9 ? Math.max(0, Math.min(1, (phiNow - phiNext) / phiNow)) : 0;
    const p10H = 1 - Math.exp(-lh * frac);
    const p10A = 1 - Math.exp(-la * frac);
    let cs = 0;
    if (focusSide === "home" && st.away_goals === 0) for (let i = 0; i < 11; i++) cs += mat[i][0];
    if (focusSide === "away" && st.home_goals === 0) for (let j = 0; j < 11; j++) cs += mat[0][j];
    const winP = focusSide === "home" ? p.home_win : p.away_win;
    const lossP = focusSide === "home" ? p.away_win : p.home_win;
    let qualP: number | null = null;
    if (ko.enabled) {
      const sim: TrajectoryQueryResult = {
        ...qBase,
        remaining_xg: { home: lh, away: la },
        probabilities: p,
        score_matrix_11x11: mat,
      };
      const res = knockoutQualification(
        sim,
        match.lambda_home_pre * (focusSide === "home" ? attM : defM),
        match.lambda_away_pre * (focusSide === "home" ? defM : attM),
        ko,
        match.total_minutes
      );
      qualP = focusSide === "home" ? res.home_qualify_prob : res.away_qualify_prob;
    }
    return { winP, drawP: p.draw, lossP, csP: cs, c10: focusSide === "home" ? p10A : p10H, qualP };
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
      sample_minutes: POSTURE_SAMPLE_MINUTES[posture] ?? 0,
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
    const qPt = trQuery(eng, m, query.state, match.added_time);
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
    substitutions: [],
    player_swaps: [],
    on_pitch_roster: [],
    bench_roster: [],
    pivot_curve,
  };
}

export function buildBroadcastDesk(fullState: MatchFullStateResponse, shots: ShotEvent[]): BroadcastCasterDeskResponse {
  const { match, current_query, markers } = fullState;
  const st = current_query.state;
  const eng = engineOf(match);
  const qH = trQuery(eng, current_query.minute, { ...st, home_goals: st.home_goals + 1 }, match.added_time);
  const qA = trQuery(eng, current_query.minute, { ...st, away_goals: st.away_goals + 1 }, match.added_time);
  const hSw = Number(((qH.probabilities.home_win - current_query.probabilities.home_win) * 100).toFixed(1));
  const aSw = Number(((qA.probabilities.away_win - current_query.probabilities.away_win) * 100).toFixed(1));
  // backend broadcast_caster.compute_next_goal_swing: home Qualify% after either next goal, knockout matches only
  const homeQualify = (q: TrajectoryQueryResult) =>
    pyRound(
      knockoutQualification(q, match.lambda_home_pre, match.lambda_away_pre, match.knockout, match.total_minutes)
        .home_qualify_prob,
      4
    );
  const qualifyIfH = match.knockout.enabled ? homeQualify(qH) : null;
  const qualifyIfA = match.knockout.enabled ? homeQualify(qA) : null;
  const analytics = buildAnalytics(match, markers, current_query, shots);
  const coach = buildCoachLab(match, current_query, "home");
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
      home_qualify_if_home_scores: qualifyIfH,
      home_qualify_if_away_scores: qualifyIfA,
      summary_vi: talking_points[0].script_vi,
      summary_en: talking_points[0].script_en,
    },
    talking_points,
    briefing_markdown_vi: `# Báo cáo trực tiếp — ${match.home_team} ${st.home_goals}–${st.away_goals} ${match.away_team}\n- ${coach.headline_call_vi}`,
    briefing_markdown_en: `# Live Tactical Briefing — ${match.home_team} ${st.home_goals}–${st.away_goals} ${match.away_team}\n- ${coach.headline_call_en}`,
  };
}

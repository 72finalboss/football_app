import type {
  CustomMatchCreateRequest,
  EventTimelineMarker,
  ExactScoreProbability,
  MatchEvent,
  MatchFullStateResponse,
  MatchProbabilities,
  MatchStateSnapshot,
  MatchSummary,
  OddsConvertResponse,
  RibbonPoint,
  TeamSide,
  TrajectoryQueryResult,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import { formatMinuteDisplay } from "@/lib/probabilityFormatters";

const EMPIRICAL_BANDS: [number, number, number][] = [
  [0, 15, 0.135],
  [15, 30, 0.145],
  [30, 45, 0.17],
  [45, 60, 0.165],
  [60, 75, 0.175],
  [75, 90, 0.21],
];
const LATE_INTENSITY = 0.21 / 15.0;

const FACTORIALS: number[] = [1];
for (let k = 1; k <= 26; k++) FACTORIALS[k] = FACTORIALS[k - 1] * k;

export function phiTimeLocal(minute: number, totalMinutes = 90, addedTime = 0): number {
  const regEnd = Math.max(1, totalMinutes);
  const extra = Math.max(0, addedTime);
  const fullEnd = regEnd + extra;
  if (minute >= fullEnd) return 0;
  if (minute <= 0) return 1;

  const scale = regEnd / 90;
  const totalWeight = 1 + LATE_INTENSITY * (extra / scale);
  let rem = 0;
  for (const [b0, b1, share] of EMPIRICAL_BANDS) {
    const start = b0 * scale;
    const end = b1 * scale;
    if (minute < end) {
      const s = Math.max(minute, start);
      rem += share * ((end - s) / (end - start));
    }
  }
  if (extra > 0 && minute < fullEnd) {
    const s = Math.max(minute, regEnd);
    rem += LATE_INTENSITY * ((fullEnd - s) / scale);
  }
  return Math.max(0, Math.min(1, rem / totalWeight));
}

function poissonPmf(k: number, lam: number): number {
  if (lam <= 1e-12) return k === 0 ? 1 : 0;
  return (Math.exp(-lam) * Math.pow(lam, k)) / FACTORIALS[k];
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
}): TrajectoryQueryResult {
  const totalMinutes = params.totalMinutes ?? 90;
  const addedTime = params.addedTime ?? 3;
  const rho0 = params.rho ?? -0.1;
  const phi = phiTimeLocal(params.minute, totalMinutes, addedTime);

  const gH = Math.max(0, Math.round(params.homeGoals));
  const gA = Math.max(0, Math.round(params.awayGoals));
  const rH = Math.max(0, Math.round(params.homeReds));
  const rA = Math.max(0, Math.round(params.awayReds));

  const diff = gH - gA;
  const fullEnd = Math.max(1, totalMinutes + addedTime);
  const progress = Math.min(1, Math.max(0, params.minute / fullEnd));
  let psiH = 1.0;
  let psiA = 1.0;
  if (diff !== 0) {
    const c = Math.min(Math.abs(diff), 2);
    const lead = Math.max(0.76, 1 - (0.03 + 0.05 * progress) * c);
    const trail = Math.min(1.3, 1 + (0.06 + 0.08 * progress) * c);
    if (diff > 0) {
      psiH = lead;
      psiA = trail;
    } else {
      psiH = trail;
      psiA = lead;
    }
  }

  const gammaH = Math.exp(-0.38 * rH + 0.28 * rA);
  const gammaA = Math.exp(-0.38 * rA + 0.28 * rH);

  const lamH = params.lambdaHomePre * phi * gammaH * psiH;
  const lamA = params.lambdaAwayPre * phi * gammaA * psiA;
  const rho = rho0 * phi;

  const matrix: number[][] = Array.from({ length: 11 }, () => Array(11).fill(0));
  let total = 0;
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
      total += p;
    }
  }

  for (let i = 0; i < Math.min(11, gH); i++) {
    for (let j = 0; j < 11; j++) matrix[i][j] = 0;
  }
  for (let j = 0; j < Math.min(11, gA); j++) {
    for (let i = 0; i < 11; i++) matrix[i][j] = 0;
  }

  let normSum = 0;
  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) normSum += matrix[i][j];
  }

  let homeWin = 0;
  let draw = 0;
  let awayWin = 0;
  const cells: ExactScoreProbability[] = [];

  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      const val = normSum > 0 ? matrix[i][j] / normSum : i === Math.min(10, gH) && j === Math.min(10, gA) ? 1 : 0;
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
  const hw = Number(homeWin.toFixed(6));
  const dr = Number(draw.toFixed(6));
  const aw = Number(Math.max(0, 1 - hw - dr).toFixed(6));

  return {
    minute: Number(params.minute.toFixed(2)),
    added_time: addedTime,
    phi_time: Number(phi.toFixed(6)),
    state: {
      home_goals: gH,
      away_goals: gA,
      home_reds: rH,
      away_reds: rA,
    },
    remaining_xg: {
      home: Number(lamH.toFixed(4)),
      away: Number(lamA.toFixed(4)),
    },
    probabilities: {
      home_win: hw,
      draw: dr,
      away_win: aw,
    },
    score_matrix_11x11: matrix,
    top_exact_scores: cells.slice(0, 5),
  };
}

export function localSolveOdds1X2(
  oddsHome: number,
  oddsDraw: number,
  oddsAway: number
): OddsConvertResponse {
  const invH = 1 / Math.max(1.01, oddsHome);
  const invD = 1 / Math.max(1.01, oddsDraw);
  const invA = 1 / Math.max(1.01, oddsAway);
  const raw = invH + invD + invA;
  const pH = invH / raw;
  const pD = invD / raw;
  const pA = invA / raw;

  let lamH = Math.max(0.3, 2.75 * (pH + 0.5 * pD));
  let lamA = Math.max(0.3, 2.75 * (pA + 0.5 * pD));

  // Coordinate gradient refinement
  for (let step = 0; step < 45; step++) {
    const q = localTrQuery({
      minute: 0,
      lambdaHomePre: lamH,
      lambdaAwayPre: lamA,
      homeGoals: 0,
      awayGoals: 0,
      homeReds: 0,
      awayReds: 0,
      addedTime: 0,
    });
    const errH = q.probabilities.home_win - pH;
    const errA = q.probabilities.away_win - pA;
    const errD = q.probabilities.draw - pD;
    lamH = Math.max(0.15, Math.min(5.2, lamH - 0.85 * errH + 0.35 * errD));
    lamA = Math.max(0.15, Math.min(5.2, lamA - 0.85 * errA + 0.35 * errD));
  }

  const fitted = localTrQuery({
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
    lambda_home_pre: Number(lamH.toFixed(3)),
    lambda_away_pre: Number(lamA.toFixed(3)),
    fair_probabilities: {
      home_win: Number(pH.toFixed(4)),
      draw: Number(pD.toFixed(4)),
      away_win: Number(pA.toFixed(4)),
    },
    fitted_probabilities: fitted.probabilities,
    overround_pct: Number(((raw - 1) * 100).toFixed(2)),
  };
}

interface OfflineMatchSeed {
  summary: Omit<MatchSummary, "state" | "probabilities">;
  allEvents: MatchEvent[];
}

const OFFLINE_MATCH_SEEDS: Record<string, OfflineMatchSeed> = {
  "live-epl-clash": {
    summary: {
      match_id: "live-epl-clash",
      mode: "live",
      league_vi: "Ngoại Hạng Anh · Trực Tiếp",
      league_en: "Premier League · Live",
      home_team: "Arsenal",
      away_team: "Liverpool",
      home_short: "ARS",
      away_short: "LIV",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.62,
      lambda_away_pre: 1.38,
      current_minute: 60,
      total_minutes: 90,
      added_time: 4,
      status: "live",
      playback_speed: 1,
      headline_vi: "Arsenal đang dẫn 1–0 ở phút 60' — Thử hỏi nếu Liverpool gỡ hòa phút 65'!",
      headline_en: "Arsenal lead 1–0 at 60' — Ask What-If Liverpool equalize at 65'!",
    },
    allEvents: [
      { id: "epl-1", minute: 28, added_minute: 0, type: "goal", team: "home", player: "Bukayo Saka", detail_vi: "", detail_en: "" },
      { id: "epl-2", minute: 68, added_minute: 0, type: "goal", team: "away", player: "Mohamed Salah", detail_vi: "", detail_en: "" },
      { id: "epl-3", minute: 79, added_minute: 0, type: "red_card", team: "away", player: "Ibrahima Konaté", detail_vi: "", detail_en: "" },
      { id: "epl-4", minute: 87, added_minute: 0, type: "goal", team: "home", player: "Martin Ødegaard", detail_vi: "", detail_en: "" },
    ],
  },
  "replay-redcard-siege": {
    summary: {
      match_id: "replay-redcard-siege",
      mode: "replay",
      league_vi: "Champions League · Kịch Bản Thẻ Đỏ",
      league_en: "Champions League · Red Card Turning Point",
      home_team: "Barcelona",
      away_team: "Paris Saint-Germain",
      home_short: "BAR",
      away_short: "PSG",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.72,
      lambda_away_pre: 1.46,
      current_minute: 60,
      total_minutes: 90,
      added_time: 5,
      status: "paused",
      playback_speed: 5,
      headline_vi: "Dẫn 1–0 nhưng vừa nhận thẻ đỏ phút 59' — Bấm Play 5x xem bước ngoặt!",
      headline_en: "Leading 1–0 right after a 59' red card — Hit Play 5x to watch the swing!",
    },
    allEvents: [
      { id: "bar-1", minute: 18, added_minute: 0, type: "goal", team: "home", player: "Raphinha", detail_vi: "", detail_en: "" },
      { id: "bar-2", minute: 59, added_minute: 0, type: "red_card", team: "home", player: "Ronald Araújo", detail_vi: "", detail_en: "" },
      { id: "bar-3", minute: 67, added_minute: 0, type: "goal", team: "away", player: "Ousmane Dembélé", detail_vi: "", detail_en: "" },
      { id: "bar-4", minute: 76, added_minute: 0, type: "goal", team: "away", player: "Vitinha", detail_vi: "", detail_en: "" },
      { id: "bar-5", minute: 89, added_minute: 0, type: "goal", team: "away", player: "Kylian Mbappé", detail_vi: "", detail_en: "" },
    ],
  },
  "replay-asean-finale": {
    summary: {
      match_id: "replay-asean-finale",
      mode: "replay",
      league_vi: "ASEAN Cup · Bảo Toàn Tỉ Số",
      league_en: "ASEAN Cup · Late Lead Defense",
      home_team: "Việt Nam",
      away_team: "Thái Lan",
      home_short: "VIE",
      away_short: "THA",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.52,
      lambda_away_pre: 1.24,
      current_minute: 66,
      total_minutes: 90,
      added_time: 5,
      status: "paused",
      playback_speed: 5,
      headline_vi: "Việt Nam dẫn 2–1 phút 66' — Hỏi Chatbot nếu tử thủ đến phút 80'!",
      headline_en: "Vietnam lead 2–1 at 66' — Test holding the score through 80'!",
    },
    allEvents: [
      { id: "vn-1", minute: 29, added_minute: 0, type: "goal", team: "home", player: "Nguyễn Xuân Son", detail_vi: "", detail_en: "" },
      { id: "vn-2", minute: 58, added_minute: 0, type: "goal", team: "home", player: "Nguyễn Xuân Son", detail_vi: "", detail_en: "" },
      { id: "vn-3", minute: 64, added_minute: 0, type: "goal", team: "away", player: "Suphanat Mueanta", detail_vi: "", detail_en: "" },
      { id: "vn-4", minute: 79, added_minute: 0, type: "red_card", team: "away", player: "Weerathep Pomphan", detail_vi: "", detail_en: "" },
      { id: "vn-5", minute: 90, added_minute: 4, type: "goal", team: "home", player: "Nguyễn Hai Long", detail_vi: "", detail_en: "" },
    ],
  },
  "replay-istanbul-comeback": {
    summary: {
      match_id: "replay-istanbul-comeback",
      mode: "replay",
      league_vi: "Kinh Điển C1 · Lội Ngược Dòng 6 Phút",
      league_en: "UCL Classic · 6-Minute Miracle Comeback",
      home_team: "AC Milan",
      away_team: "Liverpool",
      home_short: "MIL",
      away_short: "LIV",
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: 1.56,
      lambda_away_pre: 1.22,
      current_minute: 52,
      total_minutes: 90,
      added_time: 3,
      status: "paused",
      playback_speed: 5,
      headline_vi: "Milan dẫn 3–0 ở phút 52' (xác suất thắng >98%) trước 6 phút điên rồ!",
      headline_en: "Milan lead 3–0 at 52' (>98% win prob) right before the 6-minute comeback!",
    },
    allEvents: [
      { id: "ist-1", minute: 1, added_minute: 0, type: "goal", team: "home", player: "Paolo Maldini", detail_vi: "", detail_en: "" },
      { id: "ist-2", minute: 39, added_minute: 0, type: "goal", team: "home", player: "Hernán Crespo", detail_vi: "", detail_en: "" },
      { id: "ist-3", minute: 44, added_minute: 0, type: "goal", team: "home", player: "Hernán Crespo", detail_vi: "", detail_en: "" },
      { id: "ist-4", minute: 54, added_minute: 0, type: "goal", team: "away", player: "Steven Gerrard", detail_vi: "", detail_en: "" },
      { id: "ist-5", minute: 56, added_minute: 0, type: "goal", team: "away", player: "Vladimír Šmicer", detail_vi: "", detail_en: "" },
      { id: "ist-6", minute: 60, added_minute: 0, type: "goal", team: "away", player: "Xabi Alonso", detail_vi: "", detail_en: "" },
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
    const t = ev.minute + ev.added_minute;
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
        });
        const hSwing = stepAfter.probabilities.home_win - stepBefore.probabilities.home_win;
        const aSwing = stepAfter.probabilities.away_win - stepBefore.probabilities.away_win;
        const icon = ev.type === "goal" ? "⚽" : "🟥";
        const lbl = formatMinuteDisplay(m, seed.summary.total_minutes);
        markers.push({
          event: ev,
          score_after: `${hG}-${aG}`,
          prob_before: stepBefore.probabilities,
          prob_after: stepAfter.probabilities,
          home_win_swing: hSwing,
          away_win_swing: aSwing,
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
  });

  return {
    match: {
      ...seed.summary,
      state: currentQuery.state,
      probabilities: currentQuery.probabilities,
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
  const seed = OFFLINE_MATCH_SEEDS[matchId];
  if (!seed) return null;
  return buildLocalFullState(seed);
}

export function createOfflineCustomMatch(req: CustomMatchCreateRequest): MatchFullStateResponse {
  const solved =
    req.odds_home && req.odds_draw && req.odds_away
      ? localSolveOdds1X2(req.odds_home, req.odds_draw, req.odds_away)
      : null;
  const lamH = solved ? solved.lambda_home_pre : req.lambda_home_pre ?? 1.55;
  const lamA = solved ? solved.lambda_away_pre : req.lambda_away_pre ?? 1.2;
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
      headline_vi: `xG đầu trận: ${lamH.toFixed(2)} vs ${lamA.toFixed(2)}`,
      headline_en: `Pre-match xG: ${lamH.toFixed(2)} vs ${lamA.toFixed(2)}`,
    },
    allEvents: [],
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
    targetMin = Math.min(90 + match.added_time, Number(mMatch[1] ?? mMatch[2]));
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
      if (!mMatch) targetMin = Math.min(90 + match.added_time, curMin + 15);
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
  const ansVi = `Ở phút ${Math.round(targetMin)}' (tỉ số ${tHG}–${tAG}): ${match.home_team} thắng ${(counterfactual.probabilities.home_win * 100).toFixed(1)}%, Hòa ${(counterfactual.probabilities.draw * 100).toFixed(1)}%, ${match.away_team} thắng ${(counterfactual.probabilities.away_win * 100).toFixed(1)}%.`;
  const ansEn = `At ${Math.round(targetMin)}' (score ${tHG}–${tAG}): ${match.home_team} win ${(counterfactual.probabilities.home_win * 100).toFixed(1)}%, Draw ${(counterfactual.probabilities.draw * 100).toFixed(1)}%, ${match.away_team} win ${(counterfactual.probabilities.away_win * 100).toFixed(1)}%.`;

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

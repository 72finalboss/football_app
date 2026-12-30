// Offline mirror of the backend What-If simulator: rule-based question parser (backend/app/chatbot/intent_parser.py,
// without the optional LLM tier), single scenarios and chains (backend/app/chatbot/scenario_simulator.py) and the
// ghost ribbon (backend/app/engine/momentum.build_ghost_ribbon).
import type {
  ChainedScenarioStep,
  ChainedStepResult,
  ChainedWhatIfResponse,
  InverseThresholdSolution,
  Language,
  MatchProbabilities,
  MatchStateSnapshot,
  MatchSummary,
  RibbonPoint,
  ScenarioIntentType,
  ScenarioSpec,
  TeamSide,
  TrajectoryQueryResult,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import { formatMinuteLabel, holdScoreSurvival, pyFixed, pyRound, trQuery, type EngineInputs } from "./engine";
import { engineOf } from "./panels";

// Python's \w / \b are Unicode-aware (Vietnamese letters are word characters); JavaScript's are ASCII-only. The
// iOS 15 WebView has no lookbehind, so a \b opening a word consumes the non-word character before it instead
// (matchStart undoes that); a \b closing a word (before |, ) or the end) is a lookahead.
const WORD = "[\\p{L}\\p{N}_]";
const NOT_WORD = "[^\\p{L}\\p{N}_]";
const LEADING_NOT_WORD = new RegExp(`^${NOT_WORD}`, "u");

function pyRe(source: string): RegExp {
  const converted = source
    .replace(/\\b(?=$|\||\))/g, `(?!${WORD})`)
    .replace(/\\b/g, `(?:^|${NOT_WORD})`)
    .replace(/\\w/g, WORD);
  return new RegExp(converted, "u");
}

// every pattern starts with a word character, so a leading non-word character is the one a \b consumed
function matchStart(m: RegExpExecArray): number {
  return m.index + (LEADING_NOT_WORD.test(m[0]) ? 1 : 0);
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const NUMBER_WORDS: [string, number][] = [
  ["một", 1],
  ["hai", 2],
  ["ba", 3],
  ["bốn", 4],
  ["năm", 5],
  ["one", 1],
  ["two", 2],
  ["three", 3],
  ["a", 1],
  ["an", 1],
  ["another", 1],
];

const HOME_PATTERNS = [
  String.raw`đội\s*chủ\s*nhà`,
  String.raw`chủ\s*nhà`,
  String.raw`đội\s*nhà`,
  String.raw`\bchủ\b`,
  String.raw`\bhome\s*team\b`,
  String.raw`\bhome\s*side\b`,
  String.raw`\bhosts?\b`,
  String.raw`\bhome\b`,
].map(pyRe);
const AWAY_PATTERNS = [
  String.raw`đội\s*khách`,
  String.raw`\bkhách\b`,
  String.raw`\baway\s*team\b`,
  String.raw`\baway\s*side\b`,
  String.raw`\bvisitors?\b`,
  String.raw`\bvisiting\b`,
  String.raw`\baway\b`,
].map(pyRe);

interface Teams {
  homeTeam: string;
  awayTeam: string;
  homeShort: string;
  awayShort: string;
}

/** The question names no scenario this match can still reach (backend ScenarioNotUnderstoodError). */
export class WhatIfNotUnderstood extends Error {
  constructor(
    readonly messageVi: string,
    readonly messageEn: string
  ) {
    super(messageEn);
    this.name = "WhatIfNotUnderstood";
  }
}

// "France win 5-0" / "Pháp thua 0-2" give the larger number to the winner; "win probability if it is 2-1" does not
const LOSES = String.raw`\bthua\b|bị\s*dẫn|\blos(?:e|es|ing)\b|\blost\b|\bbeaten\b|\btrail(?:s|ing)?\b`;
const WINS = String.raw`\bthắng\b|\bdẫn\b|\bwins?\b|\bwon\b|\bwinning\b|\bbeats?\b|\bleads?\b|\bleading\b`;
const UP_TO_SCORE = String.raw`(?:(?!nếu|khi\s|if\s|when\s|prob|chance|odds|tỉ\s*số|tỷ\s*số)[^\d,;])*$`;
// not the "10-15" of "10-15 phút nữa"
const SCORE = pyRe(String.raw`\b(\d{1,2})\s*[-–:]\s*(\d{1,2})(?!\d|\s*(?:phút|minutes?|mins?|'|%))`);
const LOSES_TO = pyRe(`(?:${LOSES})${UP_TO_SCORE}`);
const WINS_TO = pyRe(`(?:${WINS})${UP_TO_SCORE}`);

// intent_parser._target_score
function targetScore(text: string, subject: TeamSide | null, cur: MatchStateSnapshot): [number, number] | null {
  const m = SCORE.exec(text);
  if (!m) return null;
  const s1 = Number(m[1]);
  const s2 = Number(m[2]);
  const before = text.slice(0, matchStart(m));
  const loses = LOSES_TO.test(before);
  const wins = !loses && WINS_TO.test(before);
  let options: [number, number][] = [
    [s1, s2],
    [s2, s1],
  ];
  if (subject !== null && (wins || loses)) {
    const homeWins = (subject === "home") === wins;
    options = [homeWins ? [Math.max(s1, s2), Math.min(s1, s2)] : [Math.min(s1, s2), Math.max(s1, s2)]];
  }
  const reachable = options.find(([h, a]) => h >= cur.home_goals && a >= cur.away_goals);
  if (reachable) return reachable;
  const now = `${cur.home_goals}–${cur.away_goals}`;
  const asked = `${options[0][0]}–${options[0][1]}`;
  throw new WhatIfNotUnderstood(
    `Đang là ${now} nên tỉ số không thể thành ${asked}.`,
    `It is ${now}, so the score cannot become ${asked}.`
  );
}

// intent_parser._detect_team_in_text
function detectTeam(text: string, t: Teams): TeamSide | null {
  const low = text.toLowerCase();
  const namePos = (name: string, short: string) => {
    const at = name ? low.indexOf(name.toLowerCase()) : -1;
    const m = short ? pyRe(String.raw`\b${escapeRegExp(short.toLowerCase())}\b`).exec(low) : null;
    return Math.min(10_000, ...[at, m ? matchStart(m) : -1].filter((p) => p >= 0));
  };
  const hName = namePos(t.homeTeam, t.homeShort);
  const aName = namePos(t.awayTeam, t.awayShort);
  if (Math.min(hName, aName) < 10_000) return hName <= aName ? "home" : "away";
  const firstHit = (patterns: RegExp[]) =>
    Math.min(
      10_000,
      ...patterns.map((p) => {
        const m = p.exec(low);
        return m ? matchStart(m) : 10_000;
      })
    );
  const hPos = firstHit(HOME_PATTERNS);
  const aPos = firstHit(AWAY_PATTERNS);
  if (hPos === 10_000 && aPos === 10_000) return null;
  return hPos <= aPos ? "home" : "away";
}

// intent_parser._extract_target_minute
function extractTargetMinute(text: string, current: number, totalMinutes: number, addedTime: number): [number, boolean] {
  const low = text.toLowerCase();
  const maxMin = totalMinutes + Math.max(0, addedTime);
  const relative = [
    String.raw`thêm\s*(\d{1,2})\s*(?:phút|'|p\b)`,
    String.raw`(\d{1,2})\s*phút\s*nữa`,
    String.raw`(?:another|next|more|for)\s*(\d{1,2})\s*(?:minutes?|mins?|')`,
    String.raw`(\d{1,2})\s*more\s*(?:minutes?|mins?)`,
  ];
  for (const pat of relative) {
    const m = pyRe(pat).exec(low);
    if (m) return [Math.min(maxMin, pyRound(current + Number(m[1]), 1)), true];
  }
  const stoppage = pyRe(String.raw`\b90\s*\+\s*(\d{1,2})\b`).exec(low);
  if (stoppage) return [Math.min(maxMin, 90 + Number(stoppage[1])), true];
  const absolute = [
    String.raw`(?:phút(?:\s*thứ)?|minute|min)\s*(\d{1,3})`,
    String.raw`\b(\d{1,3})(?:st|nd|rd|th)\s*min`,
    String.raw`(?:đến|tới|trước|ở|tại|at|until|till|before|by)\s*(\d{1,3})\s*'`,
    String.raw`\b(\d{1,3})\s*'`,
  ];
  for (const pat of absolute) {
    const m = pyRe(pat).exec(low);
    if (m) {
      const val = Number(m[1]);
      if (val > Math.max(maxMin, current)) {
        const end = formatMinuteLabel(maxMin, totalMinutes);
        throw new WhatIfNotUnderstood(
          `Trận này dự kiến kết thúc ở phút ${end}, nên không có phút ${m[1]}.`,
          `This match is expected to end at ${end}, so there is no minute ${m[1]}.`
        );
      }
      return [val, true];
    }
  }
  if (low.includes("hết hiệp 1") || low.includes("half time") || low.includes("halftime")) return [45, true];
  if (low.includes("cuối trận") || low.includes("end of the match")) return [totalMinutes, true];
  return [Math.min(maxMin, pyRound(current, 1)), false];
}

function extractThreshold(text: string): number | null {
  const m = /(\d{1,2}(?:\.\d+)?)\s*%/u.exec(text);
  if (!m) return null;
  const val = Number(m[1]) / 100;
  return val >= 0.05 && val <= 0.999 ? val : null;
}

const anyMatch = (patterns: string[], text: string) => patterns.some((p) => pyRe(p).test(text));

/** intent_parser.parse_what_if_intent (rule engine; offline there is no LLM tier). Throws `WhatIfNotUnderstood`. */
export function parseWhatIfIntent(
  req: WhatIfQueryRequest,
  current: number,
  cur: MatchStateSnapshot,
  t: Teams,
  totalMinutes: number,
  addedTime: number
): ScenarioSpec {
  const spec = (s: Partial<ScenarioSpec> & Pick<ScenarioSpec, "intent_type" | "target_minute">): ScenarioSpec => ({
    baseline_minute: s.target_minute,
    compare_against_current: false,
    target_home_goals: cur.home_goals,
    target_away_goals: cur.away_goals,
    target_home_reds: cur.home_reds,
    target_away_reds: cur.away_reds,
    target_team: null,
    target_win_prob_threshold: null,
    parser_source: "rule_engine",
    description_vi: "",
    description_en: "",
    ...s,
  });

  const overrides = [
    req.override_minute,
    req.override_home_goals,
    req.override_away_goals,
    req.override_home_reds,
    req.override_away_reds,
  ];
  if (overrides.some((v) => v !== undefined && v !== null)) {
    const tMin = req.override_minute ?? current;
    const tHg = Math.max(cur.home_goals, req.override_home_goals ?? cur.home_goals);
    const tAg = Math.max(cur.away_goals, req.override_away_goals ?? cur.away_goals);
    const tHr = Math.max(cur.home_reds, req.override_home_reds ?? cur.home_reds);
    const tAr = Math.max(cur.away_reds, req.override_away_reds ?? cur.away_reds);
    const same = tHg === cur.home_goals && tAg === cur.away_goals && tHr === cur.home_reds && tAr === cur.away_reds;
    const compare = same && Math.abs(tMin - current) > 0.5;
    const m = pyRound(tMin);
    return spec({
      intent_type: compare ? "hold_score" : "custom_slider",
      target_minute: tMin,
      baseline_minute: compare ? current : tMin,
      compare_against_current: compare,
      target_home_goals: tHg,
      target_away_goals: tAg,
      target_home_reds: tHr,
      target_away_reds: tAr,
      parser_source: "slider",
      description_vi: `Giả lập phút ${m}': tỉ số ${tHg}-${tAg}, thẻ đỏ ${tHr}-${tAr}`,
      description_en: `Simulated at ${m}': score ${tHg}-${tAg}, red cards ${tHr}-${tAr}`,
    });
  }

  const question = (req.question ?? "").trim();
  const low = question.toLowerCase();
  const [targetMin, explicit] = extractTargetMinute(question, current, totalMinutes, addedTime);
  const mentioned = detectTeam(question, t);
  const favored: TeamSide = mentioned ?? (cur.away_goals > cur.home_goals ? "away" : "home");
  const threshold = extractThreshold(question);

  const inverseGoals = [
    String.raw`mấy\s*bàn`,
    String.raw`bao\s*nhiêu\s*bàn`,
    String.raw`cần\s*ghi`,
    String.raw`how\s*many\s*(?:more\s*)?goals`,
    String.raw`goals?\s*(?:needed|required)`,
  ];
  if (anyMatch(inverseGoals, low)) {
    return spec({
      intent_type: "inverse_goals",
      target_minute: explicit ? targetMin : Math.min(totalMinutes, Math.max(current + 10, 75)),
      baseline_minute: current,
      compare_against_current: true,
      target_team: favored,
      target_win_prob_threshold: threshold ?? 0.9,
    });
  }

  const inverseMinute = [
    String.raw`đến\s*phút\s*(?:mấy|nào|bao\s*nhiêu)`,
    String.raw`phút\s*(?:mấy|nào|bao\s*nhiêu)\s*thì`,
    String.raw`(?:what|which)\s*minute`,
    String.raw`how\s*long\s*must`,
  ];
  if (anyMatch(inverseMinute, low) && threshold !== null) {
    return spec({
      intent_type: "inverse_minute",
      target_minute: totalMinutes,
      baseline_minute: current,
      compare_against_current: true,
      target_team: favored,
      target_win_prob_threshold: threshold,
    });
  }

  const holdKeywords = [
    String.raw`giữ\s*nguyên`,
    String.raw`bảo\s*toàn`,
    String.raw`tử\s*thủ`,
    String.raw`không\s*(?:có\s*thêm\s*bàn|thủng\s*lưới|bàn\s*thắng)`,
    String.raw`giữ\s*tỉ\s*số`,
    String.raw`giữ\s*tỷ\s*số`,
    String.raw`hold\s*(?:the\s*|this\s*)?(?:score|lead)`,
    String.raw`keep\s*(?:the\s*|this\s*)?(?:score|lead|clean\s*sheet)`,
    String.raw`score(?:line)?\s*(?:holds?|stays?)`,
    String.raw`park\s*the\s*bus`,
  ];
  let isHold = anyMatch(holdKeywords, low) || pyRe(String.raw`\bstays?\s+(?:at\s+|the\s+same|\d+\s*[-–]\s*\d+)`).test(low);
  const held = isHold ? targetScore(low, mentioned, cur) : null;
  // "it stays 2-0" at 1-0: a goal comes first
  if (held && (held[0] !== cur.home_goals || held[1] !== cur.away_goals)) isHold = false;
  if (isHold && !pyRe(String.raw`thẻ\s*đỏ|red\s*card|sent\s*off|gỡ\s*hòa|equaliz`).test(low)) {
    return spec({
      intent_type: "hold_score",
      target_minute: explicit && targetMin > current ? targetMin : Math.min(totalMinutes + addedTime, current + 15),
      baseline_minute: current,
      compare_against_current: true,
      target_team: favored,
    });
  }

  let tHg = cur.home_goals;
  let tAg = cur.away_goals;
  let tHr = cur.home_reds;
  let tAr = cur.away_reds;
  const matched: ScenarioIntentType[] = [];
  let clauses = low
    .split(pyRe(String.raw`\bvừa\b|\bvà\b|\bđồng thời\b|\bcùng lúc\b|\band\b|\bwhile\b|,|;`))
    .map((c) => c.trim())
    .filter(Boolean);
  if (clauses.length === 0) clauses = [low];
  let active: TeamSide | null = mentioned;

  for (const clause of clauses) {
    active = detectTeam(clause, t) ?? active;

    if (pyRe(String.raw`thẻ\s*đỏ|bị\s*đuổi|mất\s*người|thiếu\s*người|10\s*người|red\s*card|sent\s*off|dismissed|10\s*men`).test(clause)) {
      const count = pyRe(String.raw`(\d)\s*(?:thẻ\s*đỏ|red\s*cards?)`).exec(clause);
      const delta = count ? Number(count[1]) : 1;
      if ((active ?? "home") === "home") tHr += delta;
      else tAr += delta;
      matched.push("red_card");
      continue;
    }

    if (pyRe(String.raw`gỡ\s*hòa|san\s*bằng|về\s*vạch\s*xuất\s*phát|quân\s*bình|equaliz|equalis|level\s*the\s*score|draw\s*level`).test(clause)) {
      if (tHg > tAg) tAg = tHg;
      else if (tAg > tHg) tHg = tAg;
      else {
        tHg += 1;
        tAg += 1;
      }
      matched.push("equalizer");
      continue;
    }

    const score = targetScore(clause, active, cur);
    if (score) {
      [tHg, tAg] = score;
      matched.push("score_change");
      continue;
    }

    if (pyRe(String.raw`thủng\s*lưới|nhận\s*(?:thêm\s*)?(?:\d+\s*)?bàn\s*thua|bị\s*(?:ghi|dẫn\s*thêm|thủng)|concede|let\s*in`).test(clause)) {
      const scorer: TeamSide = (active ?? "home") === "home" ? "away" : "home";
      const num = pyRe(String.raw`(\d+)\s*(?:bàn|goals?)`).exec(clause);
      const delta = num ? Number(num[1]) : 1;
      if (scorer === "home") tHg += delta;
      else tAg += delta;
      matched.push("score_change");
      continue;
    }

    if (
      pyRe(
        String.raw`ghi\s*(?:thêm\s*)?(?:\w+\s*)?bàn|mở\s*tỉ\s*số|mở\s*tỷ\s*số|vươn\s*lên|dẫn\s*trước|nâng\s*cách\s*biệt|nới\s*rộng|scores?|nets?\s*a|takes?\s*the\s*lead`
      ).test(clause)
    ) {
      const num = pyRe(String.raw`(\d+)\s*(?:bàn|goals?)`).exec(clause);
      let delta = 1;
      if (num) delta = Number(num[1]);
      else {
        const word = NUMBER_WORDS.find(([w]) => pyRe(String.raw`\b${escapeRegExp(w)}\s*(?:bàn|goals?)\b`).test(clause));
        if (word) delta = word[1];
      }
      if ((active ?? "home") === "home") tHg += delta;
      else tAg += delta;
      matched.push("score_change");
    }
  }

  const notUnderstood = new WhatIfNotUnderstood(
    `Tôi chưa hiểu câu hỏi này. Hãy nêu một biến cố, một tỉ số hoặc một phút, ví dụ: “${t.awayTeam} ghi bàn thì sao?”`,
    `I didn't understand that. Name an event, a score or a minute, for example “What if ${t.awayTeam} score?”`
  );
  if (Math.max(tHg, tAg) > 15 || Math.max(tHr, tAr) > 5) throw notUnderstood;
  if (matched.length > 0) {
    return spec({
      intent_type: matched.length > 1 ? "compound" : matched[0],
      target_minute: targetMin,
      target_home_goals: tHg,
      target_away_goals: tAg,
      target_home_reds: tHr,
      target_away_reds: tAr,
      target_team: active,
    });
  }

  // only a minute asked about ("Còn phút 80 thì sao?"): the score as it is until then
  if (!explicit) throw notUnderstood;
  return spec({
    intent_type: "hold_score",
    target_minute: targetMin,
    baseline_minute: current,
    compare_against_current: true,
    target_team: favored,
  });
}

function ribbonPoint(
  minute: number,
  labelMinute: number,
  totalMinutes: number,
  q: TrajectoryQueryResult,
  st: MatchStateSnapshot,
  isPostEvent = false
): RibbonPoint {
  return {
    minute: pyRound(minute, 2),
    label: formatMinuteLabel(labelMinute, totalMinutes),
    home_win: q.probabilities.home_win,
    draw: q.probabilities.draw,
    away_win: q.probabilities.away_win,
    home_goals: st.home_goals,
    away_goals: st.away_goals,
    home_reds: st.home_reds,
    away_reds: st.away_reds,
    event_id: null,
    is_post_event: isPostEvent,
  };
}

const sameState = (a: MatchStateSnapshot, b: MatchStateSnapshot) =>
  a.home_goals === b.home_goals && a.away_goals === b.away_goals && a.home_reds === b.home_reds && a.away_reds === b.away_reds;

// backend momentum.build_ghost_ribbon
function ghostRibbon(
  eng: EngineInputs,
  current: number,
  curState: MatchStateSnapshot,
  target: number,
  targetState: MatchStateSnapshot,
  addedTime: number
): RibbonPoint[] {
  const total = eng.totalMinutes;
  const fullEnd = total + Math.max(0, addedTime);
  const startM = Math.max(0, Math.min(current, target));
  const simM = Math.max(0, Math.min(fullEnd, target));
  const ghost: RibbonPoint[] = [];
  if (simM > current + 0.5) {
    for (let m = current; m < simM - 0.05; m += 1) {
      ghost.push(ribbonPoint(m, m, total, trQuery(eng, m, curState, addedTime), curState));
    }
    if (!sameState(targetState, curState)) {
      const pre = trQuery(eng, simM, curState, addedTime);
      ghost.push(ribbonPoint(Math.max(startM, simM - 0.01), simM, total, pre, curState));
    }
  }
  const post = new Set<number>([pyRound(simM, 2), pyRound(fullEnd, 2)]);
  for (let k = Math.trunc(simM) + 1; k < Math.trunc(fullEnd) + 1; k += 2) post.add(k);
  [...post]
    .sort((a, b) => a - b)
    .forEach((m, idx) => {
      ghost.push(ribbonPoint(m, m, total, trQuery(eng, m, targetState, addedTime), targetState, idx === 0));
    });
  return ghost;
}

const deltas = (after: MatchProbabilities, before: MatchProbabilities): MatchProbabilities => ({
  home_win: pyRound(after.home_win - before.home_win, 6),
  draw: pyRound(after.draw - before.draw, 6),
  away_win: pyRound(after.away_win - before.away_win, 6),
});

const deltaMatrix = (after: number[][], before: number[][]) =>
  after.map((row, i) => row.map((v, j) => pyRound(v - before[i][j], 6)));

const winProb = (q: TrajectoryQueryResult, team: TeamSide) =>
  team === "home" ? q.probabilities.home_win : q.probabilities.away_win;

// scenario_simulator._solve_inverse_goals / _solve_inverse_minute
function solveInverse(
  eng: EngineInputs,
  scenario: ScenarioSpec,
  current: number,
  cur: MatchStateSnapshot,
  addedTime: number
): [ScenarioSpec, InverseThresholdSolution] {
  const team = scenario.target_team ?? "home";
  if (scenario.intent_type === "inverse_goals") {
    const threshold = scenario.target_win_prob_threshold || 0.9;
    let best = 0;
    for (let extra = 0; extra < 8; extra++) {
      const hg = cur.home_goals + (team === "home" ? extra : 0);
      const ag = cur.away_goals + (team === "away" ? extra : 0);
      const p = winProb(trQuery(eng, scenario.target_minute, { ...cur, home_goals: hg, away_goals: ag }, addedTime), team);
      best = p;
      if (p >= threshold) {
        return [
          { ...scenario, target_home_goals: hg, target_away_goals: ag, baseline_minute: scenario.target_minute, compare_against_current: false },
          { achievable: true, threshold, team, required_additional_goals: extra, required_minute: null, achieved_probability: p },
        ];
      }
    }
    return [
      {
        ...scenario,
        target_home_goals: cur.home_goals + (team === "home" ? 7 : 0),
        target_away_goals: cur.away_goals + (team === "away" ? 7 : 0),
        baseline_minute: scenario.target_minute,
        compare_against_current: false,
      },
      { achievable: false, threshold, team, required_additional_goals: 7, required_minute: null, achieved_probability: best },
    ];
  }
  const threshold = scenario.target_win_prob_threshold || 0.85;
  const fullEnd = eng.totalMinutes + Math.max(0, addedTime);
  let best = 0;
  for (let m = pyRound(current); m <= fullEnd; m++) {
    const p = winProb(trQuery(eng, m, cur, addedTime), team);
    best = p;
    if (p >= threshold) {
      return [
        { ...scenario, target_minute: m },
        { achievable: true, threshold, team, required_additional_goals: null, required_minute: m, achieved_probability: p },
      ];
    }
  }
  return [
    { ...scenario, target_minute: fullEnd },
    { achievable: false, threshold, team, required_additional_goals: null, required_minute: null, achieved_probability: best },
  ];
}

/** scenario_simulator.run_what_if_simulation (the answer text is the offline summary, not the backend's prose). */
export function runWhatIf(match: MatchSummary, req: WhatIfQueryRequest): WhatIfSimulationResponse {
  const eng = engineOf(match);
  const current = match.current_minute;
  const cur = match.state;
  const added = req.added_time ?? match.added_time;
  let scenario = parseWhatIfIntent(
    req,
    current,
    cur,
    { homeTeam: match.home_team, awayTeam: match.away_team, homeShort: match.home_short, awayShort: match.away_short },
    eng.totalMinutes,
    added
  );
  let inverse: InverseThresholdSolution | null = null;
  if (scenario.intent_type === "inverse_goals" || scenario.intent_type === "inverse_minute") {
    [scenario, inverse] = solveInverse(eng, scenario, current, cur, added);
  }

  const target: MatchStateSnapshot = {
    home_goals: scenario.target_home_goals,
    away_goals: scenario.target_away_goals,
    home_reds: scenario.target_home_reds,
    away_reds: scenario.target_away_reds,
  };
  const baseline = trQuery(eng, scenario.baseline_minute, cur, added);
  const counterfactual = trQuery(eng, scenario.target_minute, target, added);
  const survival =
    (scenario.intent_type === "hold_score" || scenario.intent_type === "inverse_minute") && scenario.target_minute > current
      ? holdScoreSurvival(eng, current, scenario.target_minute, cur, added)
      : null;

  const at = formatMinuteLabel(scenario.target_minute, eng.totalMinutes);
  const p = counterfactual.probabilities;
  const scTxt = counterfactual.scoreline_prediction?.most_likely_score.score ?? `${target.home_goals}-${target.away_goals}`;
  const pct = (v: number) => (v * 100).toFixed(1);
  const ansVi = `Ở phút ${at} (tỉ số ${target.home_goals}–${target.away_goals}): ${match.home_team} thắng ${pct(p.home_win)}%, Hòa ${pct(p.draw)}%, ${match.away_team} thắng ${pct(p.away_win)}% · Tỉ số dự báo #1: ${scTxt}.`;
  const ansEn = `At ${at} (score ${target.home_goals}–${target.away_goals}): ${match.home_team} win ${pct(p.home_win)}%, Draw ${pct(p.draw)}%, ${match.away_team} win ${pct(p.away_win)}% · #1 Predicted Score: ${scTxt}.`;
  const question = (req.question ?? "").trim();
  const lang = req.lang ?? "vi";

  return {
    question: question || (lang === "vi" ? scenario.description_vi : scenario.description_en),
    lang,
    scenario,
    baseline,
    counterfactual,
    deltas: deltas(counterfactual.probabilities, baseline.probabilities),
    delta_matrix_11x11: deltaMatrix(counterfactual.score_matrix_11x11, baseline.score_matrix_11x11),
    ghost_ribbon: ghostRibbon(eng, current, cur, scenario.target_minute, target, added),
    survival_probability: survival,
    inverse_solution: inverse,
    answer_vi: ansVi,
    answer_en: ansEn,
    answer: lang === "vi" ? ansVi : ansEn,
  };
}

export interface ChainContext {
  engine: EngineInputs;
  currentMinute: number;
  state: MatchStateSnapshot;
  homeTeam: string;
  awayTeam: string;
  addedTime: number;
}

/** scenario_simulator.run_chained_what_if */
export function runChainedWhatIf(ctx: ChainContext, steps: ChainedScenarioStep[], lang: Language): ChainedWhatIfResponse {
  const { engine: eng, homeTeam, awayTeam, addedTime } = ctx;
  const total = eng.totalMinutes;
  const fullEnd = total + Math.max(0, addedTime);
  const ordered = [...steps].sort((a, b) => a.minute - b.minute);
  const baseline = trQuery(eng, ctx.currentMinute, ctx.state, addedTime);

  let runningMin = ctx.currentMinute;
  let running: MatchStateSnapshot = { ...ctx.state };
  const stepResults: ChainedStepResult[] = [];
  const ghost: RibbonPoint[] = [];
  let joint = 1;

  const appendSegment = (mStart: number, mEnd: number, st: MatchStateSnapshot) => {
    for (let m = mStart; m < mEnd - 0.1; m += 2) ghost.push(ribbonPoint(m, m, total, trQuery(eng, m, st, addedTime), st));
  };

  let prev = baseline;
  ordered.forEach((step, i) => {
    const stepMin = Math.max(runningMin, Math.min(fullEnd, step.minute));
    appendSegment(runningMin, stepMin, running);
    const intervalSurvival = holdScoreSurvival(eng, runningMin, stepMin, running, addedTime);
    joint *= intervalSurvival;

    const qPre = trQuery(eng, stepMin, running, addedTime);
    if (step.event_type !== "hold") {
      ghost.push(ribbonPoint(Math.max(runningMin, stepMin - 0.01), stepMin, total, qPre, running));
    }

    const next = { ...running };
    let labelVi: string;
    let labelEn: string;
    if (step.event_type === "home_goal") {
      next.home_goals += 1;
      labelVi = `⚽ ${homeTeam} ghi bàn`;
      labelEn = `⚽ ${homeTeam} scores`;
    } else if (step.event_type === "away_goal") {
      next.away_goals += 1;
      labelVi = `⚽ ${awayTeam} ghi bàn`;
      labelEn = `⚽ ${awayTeam} scores`;
    } else if (step.event_type === "home_red") {
      next.home_reds = Math.min(5, next.home_reds + 1);
      labelVi = `🟥 ${homeTeam} nhận thẻ đỏ`;
      labelEn = `🟥 ${homeTeam} red card`;
    } else if (step.event_type === "away_red") {
      next.away_reds = Math.min(5, next.away_reds + 1);
      labelVi = `🟥 ${awayTeam} nhận thẻ đỏ`;
      labelEn = `🟥 ${awayTeam} red card`;
    } else {
      labelVi = `🛡️ Giữ nguyên tỉ số đến ${formatMinuteLabel(stepMin, total)}`;
      labelEn = `🛡️ Hold score through ${formatMinuteLabel(stepMin, total)}`;
    }

    const qPost = trQuery(eng, stepMin, next, addedTime);
    ghost.push(ribbonPoint(stepMin, stepMin, total, qPost, next, true));
    const ref = step.event_type === "hold" ? prev : qPre;
    stepResults.push({
      step_index: i + 1,
      minute: pyRound(stepMin, 1),
      event_type: step.event_type,
      label_vi: labelVi,
      label_en: labelEn,
      score_after: `${next.home_goals}–${next.away_goals}`,
      reds_after: `${next.home_reds}–${next.away_reds}`,
      probabilities_before: ref.probabilities,
      probabilities_after: qPost.probabilities,
      step_deltas: deltas(qPost.probabilities, ref.probabilities),
      interval_survival_prob: pyRound(intervalSurvival, 4),
    });
    runningMin = stepMin;
    running = next;
    prev = qPost;
  });

  appendSegment(runningMin + 2, fullEnd, running);
  ghost.push(ribbonPoint(fullEnd, fullEnd, total, trQuery(eng, fullEnd, running, addedTime), running));

  const final = prev;
  const cum = deltas(final.probabilities, baseline.probabilities);
  const b = baseline.probabilities;
  const f = final.probabilities;
  const pct = (v: number) => pyFixed(v * 100, 1);
  const signed = (v: number) => {
    const s = pyFixed(v * 100, 1);
    return s.startsWith("-") ? s : `+${s}`;
  };
  const at = formatMinuteLabel(runningMin, total);
  const score = `${running.home_goals}–${running.away_goals}`;
  return {
    lang,
    baseline,
    final_result: final,
    cumulative_deltas: cum,
    delta_matrix_11x11: deltaMatrix(final.score_matrix_11x11, baseline.score_matrix_11x11),
    steps: stepResults,
    joint_hold_likelihood: pyRound(joint, 5),
    ghost_ribbon: ghost,
    summary_vi:
      `Sau chuỗi **${stepResults.length} biến cố** (tỉ số cuối chuỗi **${score}** tại **${at}**): **${homeTeam}** ` +
      `**${pct(b.home_win)}% → ${pct(f.home_win)}%** (**${signed(cum.home_win)}%**), **${awayTeam}** ` +
      `**${pct(b.away_win)}% → ${pct(f.away_win)}%** (**${signed(cum.away_win)}%**).`,
    summary_en:
      `After **${stepResults.length} chained events** (reaching **${score}** at **${at}**): **${homeTeam}** shifts ` +
      `**${pct(b.home_win)}% → ${pct(f.home_win)}%** (**${signed(cum.home_win)}%**), **${awayTeam}** shifts ` +
      `**${pct(b.away_win)}% → ${pct(f.away_win)}%** (**${signed(cum.away_win)}%**).`,
  };
}

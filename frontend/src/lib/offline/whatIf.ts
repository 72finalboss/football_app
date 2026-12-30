// The What-If simulator: a rule-based parser of Vietnamese and English questions, single scenarios, chains of events
// and the dashed "ghost" ribbon. It runs only here, on the device.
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
import { withMatchNames } from "./countryNames";
import { formatMinuteLabel, holdScoreSurvival, pyFixed, pyRound, trQuery, type EngineInputs } from "./engine";
import { engineOf } from "./panels";

// Python's \w / \b are Unicode-aware (Vietnamese letters are word characters); JavaScript's are ASCII-only. The
// iOS 15 WebView has no lookbehind, so a \b opening a word consumes the non-word character before it instead
// (matchStart undoes that); a \b closing a word (before |, ) or the end) is a lookahead.
const WORD = "[\\p{L}\\p{N}_]";
const NOT_WORD = "[^\\p{L}\\p{N}_]";
const LEADING_NOT_WORD = new RegExp(`^${NOT_WORD}`, "u");

function pyRe(source: string, flags = "u"): RegExp {
  const converted = source
    .replace(/\\b(?=$|\||\))/g, `(?!${WORD})`)
    .replace(/\\b/g, `(?:^|${NOT_WORD})`)
    .replace(/\\w/g, WORD);
  return new RegExp(converted, flags);
}

// every pattern starts with a word character, so a leading non-word character is the one a \b consumed
function matchStart(m: RegExpExecArray): number {
  return m.index + (LEADING_NOT_WORD.test(m[0]) ? 1 : 0);
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Python's `re.sub(source, by, text)`: the character a \b consumed stays. */
const pySub = (source: string, by: string, text: string, flags = "gu") =>
  text.replace(pyRe(source, flags), (m) => (LEADING_NOT_WORD.test(m) ? m[0] : "") + by);

const NUMBER_WORDS: Record<string, number> = Object.fromEntries(
  ["một hai ba bốn năm sáu bảy tám chín mười", "one two three four five six seven eight nine ten"].flatMap((words) =>
    words.split(" ").map((word, i) => [word, i + 1])
  )
);
// What can happen in a clause
const RED_CARD =
  String.raw`thẻ\s*đỏ|bị\s*đuổi|(?:mất|thiếu)\s*(?:\w+\s+)?người|10\s*người|red\s*card|sent\s*off|dismissed|(?:10|ten)\s*men` +
  String.raw`|los(?:e|es|ing|t)\s+(?:\w+\s+)?(?:man|men|players?)\b|(?:a|one)\s+(?:man|player)\s+(?:down|less|short|light)\b`;
const EQUALIZER =
  String.raw`gỡ\s*h(?:òa|oà)|san\s*bằng|cân\s*bằng\s*t[ỉỷ]\s*số|về\s*vạch\s*xuất\s*phát|quân\s*bình` +
  String.raw`|equaliz|equalis|level\s*the\s*score|draw\s*level`;
const FALLS_BEHIND = String.raw`(?:falls?|goe?s?)\s*behind`;
const CONCEDES =
  String.raw`thủng\s*lưới|nhận\s+(?:\w+\s+){0,2}bàn\s*thua|bị\s*(?:ghi|dẫn\s*thêm|dẫn\s*trước|thủng)|phản\s*lưới` +
  String.raw`|concede|let\s*in|own\s*goal|${FALLS_BEHIND}`;
const TAKES_LEAD = String.raw`vươn\s*lên|dẫn\s*trước|takes?\s*the\s*lead|goe?s?\s*ahead`;
const SCORES =
  String.raw`ghi\s+(?:\w+\s+){0,3}bàn|lập\s*công|mở\s*t[ỉỷ]\s*số|nâng\s*cách\s*biệt|nới\s*rộng|rút\s*ngắn` +
  String.raw`|scores?|nets?\s*a|pulls?\s*one\s*back|(?:double|extend|increase)s?\s+(?:the|their)\s+lead|${TAKES_LEAD}`;
const EVENT = String.raw`${RED_CARD}|${EQUALIZER}|${CONCEDES}|${SCORES}`;
const HOLDS =
  String.raw`giữ\s*nguyên|giữ\s*sạch\s*lưới|bảo\s*toàn|tử\s*thủ|giữ\s*t[ỉỷ]\s*số|không\s*(?:thay\s*)?đổi` +
  String.raw`|hold\s*(?:the\s*|this\s*)?(?:score|lead)|keep\s*(?:the\s*|this\s*|a\s*)?(?:score|lead|clean\s*sheet)|park\s*the\s*bus` +
  String.raw`|(?:score(?:line)?\s*)?(?:is\s+(?:the\s+same|unchanged)|(?:doesn't|does\s+not|won't)\s+change)|score(?:line)?\s*(?:holds?|stays?|remains?)` +
  String.raw`|nothing\s+(?:changes|happens)|(?:stays?|remains?)\s+(?:the\s+same(?:\s+score)?|at\s+|(?=\d+\s*[-–]\s*\d))`;
// What a question asks about ("what are France's chances if ...", "... thì France có gỡ hòa được không"), not what it supposes
const ASKED_FIRST = String.raw`^.*?\b(?:if|nếu)\b`;
const ASKED_ABOUT =
  String.raw`${ASKED_FIRST}|\bthì(?!\w)(?:(?!(?:nếu|khi)\b).)*` +
  String.raw`|,\s*(?:then\s+)?(?:can|could|will|would|what|who|how|is|are|do|does)(?!\w).*`;
// Taken out before the rest is read: a formation ("4-3-3") is no score, and what does not happen ("France don't score",
// "không bị thẻ đỏ") is no event. Up to four words may stand between the "not" and what it is about.
const NOT =
  String.raw`\b(?:no|not|never|nobody|no-one|neither|nor|without|cannot|\w+n't|(?:do|does|did|wo|ca)nt|miss(?:es|ed)?` +
  String.raw`|(?:fail(?:s|ed)?|unable)\s+to|không|chưa|chẳng|bỏ\s*lỡ)` +
  String.raw`(?:\s+(?!(?:but|and|if|when|still|only|mà|nhưng|và|nếu|khi|thì|vẫn|chỉ)\b)(?:\w|['-])+){0,4}?\s+`;
const FORMATION = String.raw`\d+(?:\s*[-–:]\s*\d+){2,}`;
const NO_EVENT =
  String.raw`${FORMATION}|(?:goal|score)less|\bscores?\s+(?:no|nothing)\b` +
  String.raw`|${NOT}(?:${HOLDS}|${EVENT})`;
// ... but nobody scoring, or a team not conceding, leaves the score as it is
const NOBODY_SCORES =
  String.raw`\b(?:nobody|no[\s-]*one|neither|no\s+(?:team|side))\s+(?:\w+\s+){0,3}score` +
  String.raw`|(?:\bno|\bwithout|(?:is|are)n't)\s+(?:\w+\s+){0,2}goals?\b` +
  String.raw`|(?:goal|score)less|(?:không|chưa|chẳng)\s+(?:có\s+|còn\s+)?(?:ai|đội\s*nào|bên\s*nào)\s+ghi` +
  String.raw`|hai\s*đội\s+(?:đều\s+|cùng\s+)?(?:không|chưa|chẳng)\s+ghi|không\s*bàn\s*thắng` +
  String.raw`|(?:không|chưa|chẳng)\s*(?:(?:có|còn|thêm)\s*)+bàn`;
const CLEAN_SHEET = String.raw`(?:không|chưa|chẳng)\s*(?:bị\s*|để\s*)?thủng\s*lưới|(?:n't|not|never)\s+concede`;
// A question with one of these is about more than its minute, even when the rules above could not read it
const MORE_THAN_A_MINUTE =
  String.raw`${FORMATION}|${EVENT}|\blos\w*\s+(?:\w+\s+)?lead\b|\bleads?\s+by\b|\bgoals?\b|\bcards?\b|\bmen\b` +
  String.raw`|penalt|injur(?!y\s*time)|substitut|\bsubs?\b|\bbrings?\s+on\b|vào\s*sân|formation|tactic|attack|\bvar\b|\bbàn\b|gỡ|thẻ|phạt` +
  String.raw`|chấn\s*thương|thay\s*(?:\w+\s+)?người|sơ\s*đồ|đội\s*hình|chiến\s*thuật|tấn\s*công`;

// What a side is called besides its name, and the words that only count when there is nothing better
const SIDES: Record<TeamSide, [string, string]> = {
  home: [String.raw`đội\s*(?:chủ\s*)?nhà|chủ\s*nhà|\bhome\s*(?:team|side)\b|\bhosts?\b`, String.raw`\bchủ\b|\bhome\b`],
  away: [String.raw`đội\s*khách|\baway\s*(?:team|side)\b|\bvisit(?:ors?|ing)\b`, String.raw`\bkhách\b|\baway\b`],
};
// Team codes that are also words of a question count only in capitals: "can" is no Canada, "a man sent off" no Man United
const CODES_AND_WORDS = "and ban can con den for hai la man may min mot new nor per was".split(" ");
// What stands before an event in a clause that names no team, when the event is still about the team named earlier: "(France
// score and) then get a red card", "they score"; not "Mbappé scores", "someone scores", "there is a red card"
const SAME_TEAM =
  String.raw`(?:.*\b(?:they|he|she|we|họ)(?!\w).*` +
  String.raw`|(?:(?:then|also|again|even|still|just|later|to|sau\s*đó|lại|còn|cũng|rồi|vẫn|chỉ)(?!\w)\s*)*` +
  String.raw`(?:(?:gets?|have|has|are|go|goes|sees?|receives?|picks?|manages?|plays?|loses?|reduced|down|bị|nhận|phải|được|để|chơi|đá|mất)` +
  String.raw`(?!\w).*)?)`;
const BOTH_TEAMS = String.raw`\bboth\b|cả\s*hai|\bđều\b|\bcùng\s+ghi\b`;

interface Teams {
  homeTeam: string;
  awayTeam: string;
  homeShort: string;
  awayShort: string;
}

/** The question names no scenario this match can still reach: better said than answered with something else. */
export class WhatIfNotUnderstood extends Error {
  constructor(
    readonly messageVi: string,
    readonly messageEn: string
  ) {
    super(messageEn);
    this.name = "WhatIfNotUnderstood";
  }
}

const notUnderstoodFor = (t: Teams) =>
  new WhatIfNotUnderstood(
    `Tôi chưa hiểu câu hỏi này. Hãy nêu một biến cố kèm tên đội (${t.homeTeam} hoặc ${t.awayTeam}), một tỉ số hoặc một phút, ví dụ: “${t.awayTeam} ghi bàn thì sao?”`,
    `I didn't understand that. Name an event and its team (${t.homeTeam} or ${t.awayTeam}), a score or a minute, for example “What if ${t.awayTeam} score?”`
  );

// "France win 5-0" / "Pháp thua 0-2" give the larger number to the winner; "win probability if it is 2-1" does not
const LOSES = String.raw`\bthua\b|bị\s*dẫn|\blos(?:e|es|ing)\b|\blost\b|\bbeaten\b|\btrail(?:s|ing)?\b|${FALLS_BEHIND}`;
const WINS = String.raw`\bthắng\b|\bdẫn\b|\blật\s*ngược\b|\bwins?\b|\bwon\b|\bwinning\b|\bbeats?\b|\bleads?\b|\bleading\b|\bahead\b`;
// from there to the score: "thắng (đậm) với tỉ số 2-1"
const UP_TO_SCORE = String.raw`(?:(?:\s+(?!khi\b|nếu\b|ở\b)\w+)?(?:\s+với)?\s+t[ỉỷ]\s*số)?(?:(?!nếu|khi\s|if\s|when\s|prob|chance|odds|t[ỉỷ]\s*số)[^\d,;])*$`;
// not the "10-15" of "10-15 phút nữa"
const SCORE = pyRe(String.raw`\b(\d{1,2})\s*[-–:]\s*(\d{1,2})(?!\d|\s*(?:(?:phút|minutes?|mins?)(?!\s*\d)|'|%))`);
const LOSES_TO = pyRe(`(?:${LOSES})${UP_TO_SCORE}`);
const WINS_TO = pyRe(`(?:${WINS})${UP_TO_SCORE}`);
// "France go 2-0 up", "2-0 to France"
const UP_AFTER_SCORE = pyRe(String.raw`^\s*(?:up(?!\w|\s+(?:to|until|till)\b)|ahead\b)`);
const DOWN_AFTER_SCORE = pyRe(String.raw`^\s*(?:down|behind)\b`);
const SCORE_FOR = pyRe(String.raw`^\s*(?:to|for|cho|nghiêng\s*về)\s+(\S+(?:\s+\S+){0,2})`);

/** How many goals or cards: "2 more goals", "hai thẻ đỏ", "scores twice"; 1 when the clause does not say. */
function howMany(clause: string, what: string): number {
  const number = `(\\d+|${Object.keys(NUMBER_WORDS).join("|")})`;
  const kind = String.raw`(?:(?:more|own|late|quick|early|extra|further|straight|unanswered)\s*)?`;
  const m =
    pyRe(String.raw`\b${number}\s*${kind}(?:${what})`).exec(clause) ??
    pyRe(String.raw`\bscore[sd]?\s+${number}(?!\w|\s*(?:[-–:']|min|phút))`).exec(clause);
  if (m) return NUMBER_WORDS[m[1]] ?? Number(m[1]);
  if (/hat[\s-]*trick/.test(clause)) return 3;
  return pyRe(String.raw`\b(?:twice|brace|couple)\b`).test(clause) ? 2 : 1;
}

/** `text` cut at its connectors ("vừa ... vừa ...", "và", "rồi", "đồng thời", "and", "while", "if", "khi"). */
function clausesOf(text: string): string[] {
  const cut = String.raw`\bvừa\b|\bvà\b|\bđồng thời\b|\bcùng lúc\b|\brồi\b|\bnếu\b|\bkhi\b|\band\b|\bwhile\b|\bif\b|\bwhen\b|,|;`;
  return text
    .split(pyRe(cut))
    .map((c) => c.trim())
    .filter(Boolean);
}

/** The [home, away] score `text` names for `subject`'s team, null when it names none. */
function targetScore(text: string, subject: TeamSide | null, cur: MatchStateSnapshot, t: Teams): [number, number] | null {
  const m = SCORE.exec(text);
  if (!m) return null;
  const s1 = Number(m[1]);
  const s2 = Number(m[2]);
  const before = text.slice(0, matchStart(m));
  const after = text.slice(m.index + m[0].length);
  const scoreFor = SCORE_FOR.exec(after);
  const winner = scoreFor ? detectTeam(scoreFor[1], t) : null;
  const loses = !winner && (LOSES_TO.test(before) || DOWN_AFTER_SCORE.test(after));
  const wins = !loses && (!!winner || WINS_TO.test(before) || UP_AFTER_SCORE.test(after));
  const team = winner ?? subject;
  let options: [number, number][] = [
    [s1, s2],
    [s2, s1],
  ];
  if (wins || loses) {
    if (team) {
      const homeWins = (team === "home") === wins;
      options = [homeWins ? [Math.max(s1, s2), Math.min(s1, s2)] : [Math.min(s1, s2), Math.max(s1, s2)]];
    } else if (!options.some(([h, a]) => h === cur.home_goals && a === cur.away_goals)) {
      throw notUnderstoodFor(t); // someone wins 2-0, but the question does not say who
    }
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

/** The team a text is about: the one it names first ("France beat Argentina", "the hosts beat France"). */
function detectTeam(text: string, t: Teams): TeamSide | null {
  const low = text.toLowerCase().replace(pyRe(String.raw`(?:\bagainst\b|vào\s*lưới).*`), "");
  const wordsOf = (name: string): string[] => name.match(/[\p{L}\p{N}_]{4,}/gu) ?? [];
  const [home, away] = [t.homeTeam.toLowerCase(), t.awayTeam.toLowerCase()];
  const found: [boolean, number, TeamSide][] = [];
  for (const [side, name, other] of [["home", home, away], ["away", away, home]] as const) {
    const [called, shortWord] = SIDES[side];
    // "Bayern" for Bayern Munich: a word of one name that the other name does not have
    const own = wordsOf(name).filter((w) => !wordsOf(other).includes(w));
    // of two names at one place the longer one is meant: "Nigeria" also starts with "Niger"
    if (name && low.includes(name)) found.push([false, low.indexOf(name) - name.length / 1000, side]);
    for (const pattern of [called, shortWord, ...own.map((w) => String.raw`\b${w}\b`)]) {
      const m = pyRe(pattern).exec(low);
      if (m) found.push([pattern === shortWord, matchStart(m) - (m.index + m[0].length - matchStart(m)) / 1000, side]);
    }
  }
  found.sort((a, b) => Number(a[0]) - Number(b[0]) || a[1] - b[1]);
  return found[0]?.[2] ?? null;
}

/** The minute a question names, and whether it names one (the current minute when not). */
function extractTargetMinute(text: string, current: number, totalMinutes: number, addedTime: number): [number, boolean] {
  const low = text.toLowerCase();
  const maxMin = totalMinutes + Math.max(0, addedTime);
  // "thêm 15 phút", "another 15 minutes", "15 phút nữa"
  const relative = [
    String.raw`thêm\s*(\d{1,2})\s*(?:phút|'|p\b)`,
    String.raw`(\d{1,2})\s*phút\s*(?:nữa|tới)`,
    String.raw`(?:another|next|more|for)\s*(\d{1,2})\s*(?:minutes?|mins?|')`,
    String.raw`(\d{1,2})\s*more\s*(?:minutes?|mins?)`,
    String.raw`\b(?:with)?in\s+(\d{1,2})\s*(?:minutes?|mins?)`,
  ];
  for (const pat of relative) {
    const m = pyRe(pat).exec(low);
    if (m) return [Math.min(maxMin, pyRound(current + Number(m[1]), 1)), true];
  }
  const stoppage = pyRe(String.raw`\b90\s*\+\s*(\d{1,2})\b`).exec(low);
  if (stoppage) return [Math.min(maxMin, 90 + Number(stoppage[1])), true];
  // "phút 65", "65th minute", "at 65'", "until 65"
  const absolute = [
    String.raw`(?:phút(?:\s*thứ)?|minute|min)\s*(\d{1,3})`,
    String.raw`\b(\d{1,3})(?:st|nd|rd|th)\s*min`,
    String.raw`(?:đến|tới|trước|ở|tại|at|until|till|before|by)\s*(\d{1,3})\s*'`,
    String.raw`\b(\d{1,3})\s*'`,
    String.raw`\b(?:đến|tới|lúc|at|until|till)\s+(\d{2,3})(?!\w|\s*(?:[-–:]\s*\d|%|men\b|players\b|người))`,
  ];
  const minutes = absolute.flatMap((pat) => [...low.matchAll(pyRe(pat, "gu"))].map((m) => Number(m[1])));
  if (minutes.length > 0) {
    const val = Math.max(...minutes); // "score at 70' and equalize at 80'": both have happened at 80'
    if (val > Math.max(maxMin, current)) {
      const end = formatMinuteLabel(maxMin, totalMinutes);
      throw new WhatIfNotUnderstood(
        `Trận này dự kiến kết thúc ở phút ${end}, nên không có phút ${val}.`,
        `This match is expected to end at ${end}, so there is no minute ${val}.`
      );
    }
    return [val, true];
  }
  if (pyRe(String.raw`(?:hết|kết\s*thúc)\s*hiệp\s*(?:1|một|đầu)|half[\s-]*time`).test(low)) return [45, true];
  const now = Math.min(maxMin, pyRound(current, 1));
  // "trong 10 phút cuối" (from their first minute), "with 10 minutes to go", "còn 10 phút"
  const lastMinutes = String.raw`(\d{1,2})\s*phút\s*cuối|\blast\s+(\d{1,2})\s*min|(\d{1,2})\s*min\w*\s*(?:left|to\s*(?:go|play)|remain)|còn\s*(\d{1,2})\s*phút`;
  const last = pyRe(lastMinutes).exec(low)?.slice(1).find(Boolean);
  if (last) return [Math.max(now, totalMinutes - Number(last)), true];
  const end = String.raw`(?:cuối|hết|kết\s*thúc)\s*trận|phút\s*(?:cuối|chót)|(?:bù|hết)\s*giờ|end\s*of\s*the\s*(?:match|game)|full[\s-]*time|final\s*whistle|last[\s-]*minute|(?:stoppage|injury)\s*time`;
  if (pyRe(end).test(low)) return [Math.max(now, totalMinutes), true];
  return [now, false];
}

function extractThreshold(text: string): number | null {
  const m = /(\d{1,2}(?:\.\d+)?)\s*%/u.exec(text);
  if (!m) return null;
  const val = Number(m[1]) / 100;
  return val >= 0.05 && val <= 0.999 ? val : null;
}

const anyMatch = (patterns: string[], text: string) => patterns.some((p) => pyRe(p).test(text));

/** The scenario a question or the sliders ask for. Throws `WhatIfNotUnderstood` when there is none this match can reach. */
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

  // a phone types 80’ and don’t, and some keyboards send an accent as a letter of its own (NFC joins them)
  let question = (req.question ?? "").normalize("NFC").trim().replace(/’/g, "'");
  question = withMatchNames(question, [t.homeTeam, t.awayTeam]);
  for (const [name, code] of [[t.homeTeam, t.homeShort], [t.awayTeam, t.awayShort]]) {
    if (!code) continue;
    const flags = CODES_AND_WORDS.includes(code.toLowerCase()) ? "gu" : "giu";
    question = pySub(String.raw`\b${escapeRegExp(code)}\b`, name, question, flags);
  }
  let low = question.toLowerCase();
  // one name, not two clauses: "beat Bosnia and Herzegovina 2-0"
  for (const name of [t.homeTeam.toLowerCase(), t.awayTeam.toLowerCase()])
    low = low.split(name).join(name.split(" and ").join(" & "));
  const supposed = pySub(ASKED_ABOUT, " ", low);
  const happens = pySub(NO_EVENT, " ", supposed);
  const notUnderstood = notUnderstoodFor(t);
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

  const noGoal =
    pyRe(CLEAN_SHEET).test(supposed) ||
    clausesOf(supposed).some((c) => pyRe(NOBODY_SCORES).test(c) && detectTeam(c, t) === null);
  const otherScore = (s: [number, number] | null) => s !== null && (s[0] !== cur.home_goals || s[1] !== cur.away_goals);
  const events = pySub(HOLDS, " ", happens);
  const isHold = (noGoal || pyRe(HOLDS).test(happens)) && !pyRe(EVENT).test(events);
  // not "it stays 2-0" at 1-0: a goal comes first
  if (isHold && !otherScore(targetScore(events, mentioned, cur, t))) {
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
  // "What are France's chances if they score?": France; "If they score, can France equalize?": it does not say
  let active: TeamSide | null = detectTeam(pyRe(ASKED_FIRST).exec(low)?.[0] ?? "", t);
  // the team named right before an event ("Argentina bị France ghi bàn"), or else the one the clause is about
  const whose = (event: string, clause: string): TeamSide => {
    const before = clause.split(pyRe(event))[0].trim();
    const team = detectTeam(before.split(/\s+/).slice(-2).join(" "), t) ?? active;
    const someoneElse = detectTeam(clause, t) === null && !pyRe(`^${SAME_TEAM}$`).test(before);
    if (!team || someoneElse || pyRe(BOTH_TEAMS).test(clause)) throw notUnderstood;
    return team;
  };

  for (const clause of clausesOf(events)) {
    active = detectTeam(clause, t) ?? active;

    if (pyRe(RED_CARD).test(clause)) {
      let cards = howMany(clause, String.raw`thẻ\s*đỏ|red\s*cards?|players|men\b|cầu\s*thủ|người`);
      if (cards === 10) cards = 1; // "10 người", "ten men" are the ones left
      if (whose(RED_CARD, clause) === "home") tHr += cards;
      else tAr += cards;
      matched.push("red_card");
      continue;
    }

    if (pyRe(EQUALIZER).test(clause)) {
      if (tHg > tAg) tAg = tHg;
      else if (tAg > tHg) tHg = tAg;
      else if (tHg === cur.home_goals && tAg === cur.away_goals) {
        // not "France score and equalize"
        tHg += 1;
        tAg += 1;
      }
      matched.push("equalizer");
      continue;
    }

    const score = targetScore(clause, active, cur, t);
    if (score) {
      [tHg, tAg] = score;
      matched.push("score_change");
      continue;
    }

    // goals for the team named ("ghi thêm 1 bàn", "scores a goal") or against it ("thủng lưới", "concedes")
    const conceded = pyRe(CONCEDES).test(clause);
    if (conceded || pyRe(SCORES).test(clause)) {
      const toHome = (whose(conceded ? CONCEDES : SCORES, clause) === "home") !== conceded;
      let goals = howMany(clause, "bàn|goals?");
      if (goals === 1 && pyRe(String.raw`\bgoals\b`).test(clause)) throw notUnderstood; // "a few goals"
      // as many as it takes to be in front
      if (pyRe(`${TAKES_LEAD}|${FALLS_BEHIND}`).test(clause)) goals = Math.max(1, goals + (toHome ? tAg - tHg : tHg - tAg));
      if (toHome) tHg += goals;
      else tAg += goals;
      matched.push("score_change");
    }
  }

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
  if (!explicit || pyRe(MORE_THAN_A_MINUTE).test(low) || otherScore(targetScore(low, mentioned, cur, t))) throw notUnderstood;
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

/** The dashed line: the score as it is until the target minute, then the scenario to the end of the match. */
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

/** The fewest extra goals by the target minute, or the earliest minute with the score held, that reach the win probability. */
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

/** One scenario, from a question or the sliders, compared with the match as it is. */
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
  const score = `${target.home_goals}–${target.away_goals}`;
  const holds = scenario.intent_type === "hold_score" && scenario.target_minute > current;
  const ansVi = `${holds ? `Nếu giữ nguyên tỉ số ${score} đến phút ${at}` : `Ở phút ${at} (tỉ số ${score})`}: ${match.home_team} thắng ${pct(p.home_win)}%, Hòa ${pct(p.draw)}%, ${match.away_team} thắng ${pct(p.away_win)}% · Tỉ số dự báo #1: ${scTxt}.`;
  const ansEn = `${holds ? `If the ${score} score holds until ${at}` : `At ${at} (score ${score})`}: ${match.home_team} win ${pct(p.home_win)}%, Draw ${pct(p.draw)}%, ${match.away_team} win ${pct(p.away_win)}% · #1 Predicted Score: ${scTxt}.`;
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

/** Events one after another, each from where the last one left the match. */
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

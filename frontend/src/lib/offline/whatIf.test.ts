// What-If runs on the device only. Every question below is asked at three scores, and what it is understood as is kept
// in __snapshots__/whatIf.test.ts.snap: `npm test` adds a new question's lines there (read them before you commit),
// and fails when an old answer changes.
import { describe, expect, it } from "vitest";
import { customMatch } from "@/lib/local/seeds";
import type {
  ChainedScenarioStep,
  LiveTacticalStats,
  MatchProbabilities,
  MatchStateSnapshot,
  MatchSummary,
  RibbonPoint,
  ScenarioSpec,
  TrajectoryQueryResult,
} from "@/types/match";
import { exactRemainingXg, holdScoreSurvival, phiTime, pyFixed, trQuery, type EngineInputs } from "./engine";
import { buildFullState } from "./match";
import { engineOf } from "./panels";
import { WhatIfNotUnderstood, parseWhatIfIntent, runChainedWhatIf, runWhatIf } from "./whatIf";

const at = (home_goals = 0, away_goals = 0, home_reds = 0, away_reds = 0): MatchStateSnapshot => ({ home_goals, away_goals, home_reds, away_reds });

const SCORES = { "0-0": at(), "2-0": at(2), "1-2": at(1, 2, 0, 1) };
const QUESTIONS = [
  "asdf qwerty", "Who will win?", "What if France score at minute 200?", "Nếu Pháp ghi bàn ở phút 97 thì sao?",
  "What if France win 5-0?", "What if France beat Argentina 3-2?", "What if Argentina lose to France 2-3?",
  "What if it is 1-0 at 80'?", "2-1 ở phút 80", "Nếu tỉ số lên 3-2 thì sao?", "Nếu France thua 2-4 thì sao?",
  "Còn phút 80 thì sao?", "What about the 85th minute?", "What if France score in the 80th minute?",
  "What if the 2-0 score holds until minute 85?", "Nếu giữ nguyên tỉ số 2-0 này đến phút 75 thì sao?",
  "What if it stays 3-0 until 80'?", "Giữ nguyên tỉ số thêm 10-15 phút nữa thì sao?",
  "What is France's win probability if it is 3-2 at 80'?", "What if France score 20 goals?",
  "Nếu đội khách bị thẻ đỏ và đội chủ nhà ghi 2 bàn ở phút 70 thì sao?", "What if FRA equalize at minute 75?",
  "Cần ghi thêm mấy bàn trước phút 80 để chắc chắn thắng trên 95%?", "How many more goals needed before minute 80 to exceed 95% win probability?",
  "Until what minute must the home team hold on to exceed 85% win probability?", "Hold the lead for another 40 minutes",
  // a formation is no score, and what does not happen is no event
  "What if France switch to 4-3-3 at minute 70?", "What if France go 4 - 2 - 3 - 1 and score?", "What if nobody scores until minute 80?",
  "Nếu không ai ghi bàn thì sao?", "What if France score and nobody else scores?", "What if France don’t score?", "Nếu France không ghi được bàn nào đến phút 80?",
  "Nếu đội khách không bị thủng lưới thì sao?", "What if there is no red card?", "What if France score but Argentina don't?",
  // whose goal or card it is, and how many
  "Nếu Pháp ghi bàn thì sao?", "Nếu Đức ghi bàn thì sao?", "Nếu Argentina bị Pháp ghi bàn thì sao?", "Pháp thua 2-4 thì sao?", "Pháp với Argentina cùng ghi bàn thì sao?", "Nếu Pháp gỡ hòa rồi ghi thêm 1 bàn thì sao?", "What if they win 5-0?", "What are France's chances if Argentina score?", "Nếu Argentina ghi bàn thì France có gỡ hòa được không?",
  "Nếu Argentina bị France ghi bàn thì sao?", "What if France score 2 more goals?", "Nếu đội khách bị hai thẻ đỏ thì sao?", "Nếu Argentina chỉ còn 10 người thì sao?",
  "What if France score an own goal?", "What if France take the lead?", "Nếu Argentina bị dẫn trước thì sao?", "What if France go 4-2 up?", "What if it is 4-2 to France?",
  "What if the hosts beat France 4-2?", "What are France's chances if they score?", "If they score, can France equalize?", "If Mbappé scores, can Argentina still win?",
  "What if both teams score?", "What if Messi scores against France?", "What if France score and then get a red card?", "What if France score and equalize?",
  "What if France score a hat-trick?", "What if France score a few goals?", "What if France lose a man at 70'?", "Nếu tỉ số là 3-2 phút 85 thì sao?", "What if fra score?",
  // something the model does not know, and the minute
  "Nếu đội khách thay người ở phút 70 thì sao?", "What if there is a goal at 80'?", "Nếu đến phút 80 thì tỉ số là 3-2?", "What if France score at 80’?",
  "What if France score in 5 minutes?", "Nếu France ghi bàn trong 10 phút cuối thì sao?", "What if France score in stoppage time?",
  "What if France score 2 at 80?", "What if France score at 70' and Argentina equalize at 80'?", "What if France score with 5 minutes left?",
  "Nếu hết trận tỉ số là 3-3 thì sao?", "What if France score and hold the lead until 80'?", "What if the score doesn't change until 80'?",
  "What if Argentina double their lead at 70'?", "Nếu France lật ngược tỉ số 4-3 thì sao?", "Nếu France thắng đậm với tỉ số 4-2 thì sao?",
];
// home, away, their codes, question: one name inside the other, a part of a name, a code that is a word too
const NAMES = [
  ["Niger", "Nigeria", "NIG", "NGA", "What if Nigeria score?"], ["Guinea", "Guinea-Bissau", "GUI", "GNB", "What if Guinea score?"],
  ["Borussia Dortmund", "Bayern Munich", "BVB", "BAY", "What if Bayern score?"], ["Real Madrid", "Real Sociedad", "RMA", "RSO", "What if Real score?"],
  ["Manchester United", "Manchester City", "MAN", "MNC", "What if Man City have a man sent off?"], ["Brazil", "Haiti", "BRA", "HAI", "Nếu Brazil bị hai thẻ đỏ thì sao?"],
  ["Bosnia and Herzegovina", "France", "BIH", "FRA", "What if France beat Bosnia and Herzegovina 2-0?"],
  // Vietnamese names of countries
  ["England", "Germany", "ENG", "GER", "Nếu Anh ghi bàn thì sao?"], ["England", "Germany", "ENG", "GER", "Nếu đức thắng 2-0 thì sao?"],
  ["England", "Germany", "ENG", "GER", "Nếu Đức bị thẻ đỏ và Anh ghi 2 bàn ở phút 70 thì sao?"], ["England", "Germany", "ENG", "GER", "Anh ấy ghi bàn thì sao?"], ["England", "Germany", "ENG", "GER", "Anh ơi nếu ghi bàn phút 80 thì sao?"],
  ["England", "Germany", "ENG", "GER", "nếu anh ghi bàn thì sao?"], ["Spain", "Portugal", "ESP", "POR", "Nếu Bồ Đào Nha thắng Tây Ban Nha 2-1 thì sao?"],
  ["Netherlands", "Czechia", "NED", "CZE", "Nếu Cộng hoà Séc thủng lưới thì sao?"], ["North Korea", "South Korea", "PRK", "KOR", "Nếu Bắc Triều Tiên dẫn trước thì sao?"],
  ["North Korea", "South Korea", "PRK", "KOR", "Nếu Hàn Quốc ghi bàn thì sao?"], ["Republic of Ireland", "Northern Ireland", "IRL", "NIR", "Nếu Bắc Ireland ghi bàn thì sao?"],
  ["Saudi Arabia", "Türkiye", "KSA", "TUR", "Nếu Ả-rập Xê-út thua Thổ Nhĩ Kỳ 0-3 thì sao?"], ["United States", "Japan", "USA", "JPN", "Nếu Nam Mỹ ghi bàn thì sao?"],
  ["United States", "Japan", "USA", "JPN", "Cập nhật giúp tôi: nếu Mỹ ghi bàn thì sao?"], ["Canada Women's", "France Women's", "CAN", "FRA", "Nếu Pháp ghi thêm 1 bàn thì sao?"],
];
const ARG_FRA = ["Argentina", "France", "ARG", "FRA"];

/** The question as asked at 60' of a match that ends at 90+4'. */
function parse(question: string, cur = at(), [homeTeam, awayTeam, homeShort, awayShort] = ARG_FRA): ScenarioSpec {
  return parseWhatIfIntent({ question }, 60, cur, { homeTeam, awayTeam, homeShort, awayShort }, 90, 4);
}

function refusal(question: string, cur = at(), teams = ARG_FRA): WhatIfNotUnderstood | null {
  try {
    parse(question, cur, teams);
    return null;
  } catch (err) {
    if (err instanceof WhatIfNotUnderstood) return err;
    throw err;
  }
}

function understoodAs(question: string, cur = at(), teams = ARG_FRA): string {
  const refused = refusal(question, cur, teams);
  if (refused) return `refused: ${refused.messageEn.split(". ")[0]}`;
  const s = parse(question, cur, teams);
  const minutes = s.compare_against_current ? `${s.baseline_minute}' to ${s.target_minute}'` : `at ${s.target_minute}'`;
  const over = s.target_win_prob_threshold === null ? "" : ` over ${s.target_win_prob_threshold}`;
  return `${s.intent_type} ${s.target_home_goals}-${s.target_away_goals}, reds ${s.target_home_reds}-${s.target_away_reds}, ${minutes}, ${s.target_team ?? "no team"}${over}`;
}

describe("what a question is understood as", () => {
  it.each(Object.entries(SCORES).flatMap(([score, cur]) => QUESTIONS.map((q) => [q, score, cur] as const)))("%j at %s", (q, _score, cur) => {
    expect(understoodAs(q, cur)).toMatchSnapshot();
  });

  it.each(NAMES)("%s - %s (%s, %s): %j", (home, away, homeShort, awayShort, q) => {
    expect(understoodAs(q, at(), [home, away, homeShort, awayShort])).toMatchSnapshot();
  });

  it.each([
    ["asdf qwerty", "I didn't understand that"],
    ["Who will win?", "I didn't understand that"],
    ["What if France score at minute 200?", "This match is expected to end at 90+4', so there is no minute 200."],
    ["What if it is 1-0 at 80'?", "It is 2–0, so the score cannot become 1–0."],
    ["What if France win 1-0?", "It is 2–0, so the score cannot become 0–1."],
    ["What if France score 20 goals?", "I didn't understand that"],
    // a formation is no score, and what does not happen is no event
    ["What if France switch to 4-3-3 at minute 70?", "I didn't understand that"],
    ["What if France don’t score?", "I didn't understand that"],
    ["Nếu Argentina không bị thẻ đỏ thì sao?", "I didn't understand that"],
    // something the model does not know is not answered as if only its minute was asked about
    ["Nếu đội khách thay người ở phút 70 thì sao?", "I didn't understand that"],
    // nobody says whose goal or card it is
    ["Nếu Đức ghi bàn thì sao?", "I didn't understand that"],
    ["What if there is a red card?", "I didn't understand that"],
    ["What if both teams score?", "I didn't understand that"],
    ["What if Argentina and France both score?", "I didn't understand that"],
    ["What if Messi scores against France?", "I didn't understand that"],
    ["If they score, can France equalize?", "I didn't understand that"],
  ])("does not answer %j with something else", (q, why) => {
    expect(understoodAs(q, at(2))).toBe(`refused: ${why}`);
  });

  it("says in both languages why it cannot answer", () => {
    expect(refusal("Who will win?")).toMatchObject({
      messageVi: "Tôi chưa hiểu câu hỏi này. Hãy nêu một biến cố kèm tên đội (Argentina hoặc France), một tỉ số hoặc một phút, ví dụ: “France ghi bàn thì sao?”",
      messageEn: "I didn't understand that. Name an event and its team (Argentina or France), a score or a minute, for example “What if France score?”",
    });
    expect(refusal("What if it is 1-0 at 80'?", at(2))!.messageVi).toBe("Đang là 2–0 nên tỉ số không thể thành 1–0.");
    expect(refusal("What if France score at minute 200?")!.messageVi).toBe("Trận này dự kiến kết thúc ở phút 90+4', nên không có phút 200.");
  });

  it.each([
    ["What if France win 5-0?", 0, 5],
    ["What if France beat Argentina 3-2?", 2, 3],
    ["Nếu Argentina thua 2-3 thì sao?", 2, 3],
    ["What is France's win probability if it is 3-2 at 80'?", 3, 2], // a score is read home first
    ["What if the 0-0 score holds until minute 75?", 0, 0],
    ["Giữ nguyên tỉ số thêm 10-15 phút nữa thì sao?", 0, 0],
    ["What if nobody scores until minute 80?", 0, 0],
    ["What if France score and hold the lead until 80'?", 0, 1],
    ["What are France's chances if Argentina score?", 1, 0],
    ["What are France's chances if they score?", 0, 1],
    ["Nếu Argentina bị France ghi bàn thì sao?", 0, 1],
    ["What if the hosts beat France 2-0?", 2, 0],
    ["Nếu tỉ số là 2-1 phút 85 thì sao?", 2, 1],
    ["Nếu France thắng với tỉ số 2-1 thì sao?", 1, 2],
    ["Khả năng thắng của France khi tỉ số 2-1?", 2, 1],
    ["What if it is 2-1 to France?", 1, 2],
    ["What if France score 2 more goals?", 0, 2],
    ["What if France score a hat-trick?", 0, 3],
    ["What if Argentina score and France equalize?", 1, 1],
  ])("gives the score in %j to the team named", (q, home, away) => {
    expect(parse(q)).toMatchObject({ target_home_goals: home, target_away_goals: away });
  });

  it.each([
    ["What if France score at 80?", 80],
    ["What if France score at 80’?", 80],
    ["What if France score in 5 minutes?", 65],
    ["What if France score with 5 minutes left?", 85],
    ["Nếu France ghi bàn trong 10 phút cuối thì sao?", 80],
    ["Nếu hết trận tỉ số là 1-1 thì sao?", 90],
    ["What if France score at 70' and Argentina equalize at 80'?", 80],
  ])("finds the minute in %j", (q, minute) => {
    expect(parse(q).target_minute).toBe(minute);
  });

  it.each([
    [["Niger", "Nigeria", "NIG", "NGA"], "What if Nigeria score?", at(0, 1)],
    [["Borussia Dortmund", "Bayern Munich", "BVB", "MUN"], "What if Bayern score?", at(0, 1)],
    [["Bosnia and Herzegovina", "France", "BIH", "FRA"], "What if France beat Bosnia and Herzegovina 2-0?", at(0, 2)],
    // codes that are also words: "man", "hai"
    [["Manchester United", "Arsenal", "MAN", "ARS"], "What if Arsenal have a man sent off?", at(0, 0, 0, 1)],
    [["Brazil", "Haiti", "BRA", "HAI"], "Nếu Brazil bị hai thẻ đỏ thì sao?", at(0, 0, 2)],
    [["Manchester United", "Arsenal", "MAN", "ARS"], "What if MAN score?", at(1)],
  ])("finds the right one of %j in %j", (teams, q, then) => {
    const s = parse(q, at(), teams);
    expect(at(s.target_home_goals, s.target_away_goals, s.target_home_reds, s.target_away_reds)).toEqual(then);
  });
});

/** Arsenal - Liverpool at `minute`, made on the device. */
function matchAt(minute: number, cur: MatchStateSnapshot): MatchSummary {
  const teams = { home_team: "Arsenal", away_team: "Liverpool", lambda_home_pre: 1.55, lambda_away_pre: 1.2 };
  const { seed } = customMatch({ ...teams, ...cur, initial_minute: minute, added_time: 3 }, "local-000000000001", "2026-12-30T12:00:00Z");
  return buildFullState(seed).match;
}

const OUTCOMES = ["home_win", "draw", "away_win"] as const;

/** Every point of the dashed line shows what the engine says at its minute and score. */
function expectEngineNumbers(ghost: RibbonPoint[], eng: EngineInputs, addedTime: number): void {
  for (const p of ghost) {
    const q = trQuery(eng, p.minute, p, addedTime).probabilities;
    // 3 decimals: the point before a goal or red card is drawn 0.01' early
    for (const k of OUTCOMES) expect(p[k]).toBeCloseTo(q[k], 3);
  }
}

function expectDifference(deltas: MatchProbabilities, table: number[][], after: TrajectoryQueryResult, before: TrajectoryQueryResult): void {
  for (const k of OUTCOMES) expect(deltas[k]).toBeCloseTo(after.probabilities[k] - before.probabilities[k], 5);
  const cells = after.score_matrix_11x11.map((row, i) => row.map((v, j) => expect.closeTo(v - before.score_matrix_11x11[i][j], 5)));
  expect(table).toEqual(cells);
}

describe("what a scenario does to the odds", () => {
  const ask = (minute: number, cur: MatchStateSnapshot, question: string) => runWhatIf(matchAt(minute, cur), { question, lang: "vi" });

  it("an equalizer", () => {
    const res = ask(60, at(1), "Nếu đội khách gỡ hòa ở phút 65 thì cán cân đảo chiều bao nhiêu %?");
    const eng = engineOf(matchAt(60, at(1)));
    expect(res.scenario).toMatchObject({ intent_type: "equalizer", target_minute: 65 });
    // both at 65': what the goal changes, not what five minutes change
    expect(res.baseline).toEqual(trQuery(eng, 65, at(1), 3));
    expect(res.counterfactual).toEqual(trQuery(eng, 65, at(1, 1), 3));
    expectDifference(res.deltas, res.delta_matrix_11x11, res.counterfactual, res.baseline);
    expect(res.deltas.home_win).toBeLessThan(-0.25);
    expect(res.answer).toMatch(/^Ở phút 65' \(tỉ số 1–1\): Arsenal thắng /);
    // the dashed line: 1-0 until 65', then 1-1 to the end
    const { ghost_ribbon: ghost } = res;
    expect([ghost[0].minute, ghost.at(-1)!.minute]).toEqual([60, 93]);
    expect(ghost.find((p) => p.is_post_event)).toMatchObject({ minute: 65, ...at(1, 1) });
    expect(ghost.every((p) => p.away_goals === (p.minute < 65 ? 0 : 1))).toBe(true);
    expectEngineNumbers(ghost, eng, 3);
  });

  it("the score as it is, with the chance that it holds", () => {
    const res = ask(58, at(1), "Nếu giữ nguyên tỉ số 1-0 này đến phút 75 thì xác suất thắng tăng lên bao nhiêu %?");
    expect(res.scenario).toMatchObject({ intent_type: "hold_score", compare_against_current: true, baseline_minute: 58, target_minute: 75 });
    expect(res.deltas.home_win).toBeGreaterThan(0.05);
    expect(res.survival_probability).toBe(holdScoreSurvival(engineOf(matchAt(58, at(1))), 58, 75, at(1), 3));
    expect(res.answer_en).toMatch(/^If the 1–0 score holds until 75': Arsenal win /);
    const more = ask(60, at(1), "If we hold the lead for another 15 minutes?");
    expect(more.scenario).toMatchObject({ intent_type: "hold_score", target_minute: 75 });
    expect(more.deltas.home_win).toBeGreaterThan(0.045);
  });

  it("a red card, alone and with a goal", () => {
    const card = ask(60, at(1), "What if Arsenal gets a red card at minute 68?");
    expect(card.scenario.intent_type).toBe("red_card");
    expect(card.counterfactual.state).toEqual(at(1, 0, 1));
    expect(card.deltas.home_win).toBeLessThan(-0.05);
    const both = ask(62, at(1), "Giả sử phút 70 đội khách vừa bị thẻ đỏ vừa bị dẫn thêm 1 bàn thì sao?");
    expect(both.scenario).toMatchObject({ intent_type: "compound", target_minute: 70 });
    expect(both.counterfactual.state).toEqual(at(2, 0, 0, 1));
    expect(both.counterfactual.probabilities.home_win).toBeGreaterThan(0.92);
  });

  it("how many goals, or until which minute, for a win probability", () => {
    const goals = ask(65, at(1, 1), "Cần ghi thêm mấy bàn trước phút 80 để chắc chắn thắng trên 95%?");
    expect(goals.inverse_solution).toMatchObject({ achievable: true, required_additional_goals: 2 });
    expect(goals.counterfactual.probabilities.home_win).toBeGreaterThanOrEqual(0.95);
    expect(trQuery(engineOf(matchAt(65, at(1, 1))), 80, at(2, 1), 3).probabilities.home_win).toBeLessThan(0.95);
    const enough = ask(65, at(3), "How many more goals does Arsenal need?");
    expect(enough.inverse_solution).toMatchObject({ achievable: true, threshold: 0.9, required_additional_goals: 0 });
    const minute = ask(55, at(1), "Until what minute must the home team hold on to exceed 85% win probability?");
    expect(minute.inverse_solution).toMatchObject({ achievable: true, required_minute: minute.scenario.target_minute });
    expect(minute.scenario.target_minute).toBeGreaterThan(55);
    expect(minute.counterfactual.probabilities.home_win).toBeGreaterThanOrEqual(0.85);
    const earlier = trQuery(engineOf(matchAt(55, at(1))), minute.scenario.target_minute - 1, at(1), 3);
    expect(earlier.probabilities.home_win).toBeLessThan(0.85);
    const already = ask(55, at(3), "Until what minute must the home team hold on to exceed 85% win probability?");
    expect(already.inverse_solution).toMatchObject({ achievable: true, required_minute: 55 });
    const level = ask(55, at(1, 1), "Until what minute must the home team hold on to exceed 85% win probability?");
    expect(level.inverse_solution).toMatchObject({ achievable: false, required_minute: null });
  });

  it("the sliders", () => {
    const sliders = { override_minute: 72, override_home_goals: 2, override_away_goals: 1, override_away_reds: 1 };
    const res = runWhatIf(matchAt(45, at()), { ...sliders, lang: "vi" });
    expect(res.scenario.intent_type).toBe("custom_slider");
    expect(res.counterfactual).toMatchObject({ minute: 72, state: at(2, 1, 0, 1) });
    expect(res.question).toBe("Giả lập phút 72': tỉ số 2-1, thẻ đỏ 0-1");
    // goals already scored stay; only the minute moved: the score as it is; the added time asked for
    expect(runWhatIf(matchAt(45, at(2)), { override_home_goals: 1 }).counterfactual.state).toEqual(at(2));
    const later = runWhatIf(matchAt(45, at(2)), { override_minute: 70, added_time: 8 });
    expect(later.scenario).toMatchObject({ intent_type: "hold_score", baseline_minute: 45, target_minute: 70 });
    expect(later.ghost_ribbon.at(-1)!.minute).toBe(98);
  });
});

const NO_FEED: LiveTacticalStats = matchAt(0, at()).live_stats;
const FEED: LiveTacticalStats = { ...NO_FEED, home_xg: 1.12, away_xg: 0.35, home_shots: 9, away_shots: 4, home_possession: 58, away_possession: 42 };
const ENGINE: EngineInputs = { lambdaHomePre: 1.45, lambdaAwayPre: 1.12, totalMinutes: 90, liveStats: FEED };

describe("a chain of events", () => {
  const chain = (minute: number, state: MatchStateSnapshot, ...steps: [number, ChainedScenarioStep["event_type"]][]) =>
    runChainedWhatIf(
      { engine: ENGINE, currentMinute: minute, state, homeTeam: "Rivertown", awayTeam: "Hillford", addedTime: 4 },
      steps.map(([m, event_type]) => ({ minute: m, event_type })),
      "en"
    );

  it.each([
    ["home_goal", "⚽ Rivertown ghi bàn", "⚽ Rivertown scores", at(2)],
    ["away_goal", "⚽ Hillford ghi bàn", "⚽ Hillford scores", at(1, 1)],
    ["home_red", "🟥 Rivertown nhận thẻ đỏ", "🟥 Rivertown red card", at(1, 0, 1)],
    ["away_red", "🟥 Hillford nhận thẻ đỏ", "🟥 Hillford red card", at(1, 0, 0, 1)],
    ["hold", "🛡️ Giữ nguyên tỉ số đến 70'", "🛡️ Hold score through 70'", at(1)],
  ] as const)("%s", (event, label_vi, label_en, then) => {
    const res = chain(60, at(1), [70, event]);
    expect(res.steps).toMatchObject([{ label_vi, label_en }]);
    expect(res.final_result).toEqual(trQuery(ENGINE, 70, then, 4));
    const after = res.ghost_ribbon.slice(res.ghost_ribbon.findIndex((p) => p.is_post_event));
    for (const p of after) expect(p).toMatchObject(then);
  });

  it("goes step by step, each from where the last one left the match", () => {
    const res = chain(60, at(1), [88, "home_red"], [70, "away_goal"], [80, "hold"]);
    expect(res.steps.map((s) => [s.step_index, s.minute, s.event_type, s.score_after, s.reds_after])).toEqual([
      [1, 70, "away_goal", "1–1", "0–0"],
      [2, 80, "hold", "1–1", "0–0"],
      [3, 88, "home_red", "1–1", "1–0"],
    ]);
    const last = trQuery(ENGINE, 88, at(1, 1, 1), 4);
    expect(res.baseline).toEqual(trQuery(ENGINE, 60, at(1), 4));
    expect(res.final_result).toEqual(last);
    expect(res.steps[2].probabilities_after).toEqual(last.probabilities);
    expect(res.steps[1].probabilities_before).toEqual(res.steps[0].probabilities_after); // a hold counts from the step before
    expectDifference(res.cumulative_deltas, res.delta_matrix_11x11, last, res.baseline);
    const holds = [holdScoreSurvival(ENGINE, 60, 70, at(1), 4), holdScoreSurvival(ENGINE, 70, 80, at(1, 1), 4), holdScoreSurvival(ENGINE, 80, 88, at(1, 1), 4)];
    expect(res.joint_hold_likelihood).toBeCloseTo(holds[0] * holds[1] * holds[2], 5);
    expect([res.ghost_ribbon[0].minute, res.ghost_ribbon.at(-1)!.minute]).toEqual([60, 94]);
    expect(res.ghost_ribbon.filter((p) => p.is_post_event).map((p) => p.minute)).toEqual([70, 80, 88]);
    // a goal or red card is a step in the line, not a slope
    expect(res.ghost_ribbon.map((p) => p.minute).filter((m) => m % 1)).toEqual([69.99, 87.99]);
    expectEngineNumbers(res.ghost_ribbon, ENGINE, 4);
    expect(res.summary_vi).toContain("chuỗi **3 biến cố** (tỉ số cuối chuỗi **1–1** tại **88'**): **Rivertown** **");
    expect(res.summary_en).toContain("**3 chained events** (reaching **1–1** at **88'**): **Rivertown** shifts **");
    const pct = (q: TrajectoryQueryResult, k: "home_win" | "away_win") => `${pyFixed(q.probabilities[k] * 100, 1)}%`;
    for (const text of [res.summary_vi, res.summary_en])
      for (const k of ["home_win", "away_win"] as const) expect(text).toContain(`${pct(res.baseline, k)} → ${pct(last, k)}`);
  });

  it("keeps a step between now and the end of the match", () => {
    const res = chain(30, at(0, 1, 1), [20, "hold"], [99, "away_red"]);
    expect(res.steps.map((s) => s.minute)).toEqual([30, 94]);
  });
});

it("the chance that a score holds is no goal at the engine's own rate over those minutes", () => {
  for (const liveStats of [null, FEED]) {
    for (const cur of [at(), at(1), at(0, 2, 1)]) {
      for (const [from, to] of [[20, 60], [60, 94], [70, 88]]) {
        const eng = { ...ENGINE, liveStats };
        const mid = (from + to) / 2; // the score counts as at the middle, the live statistics as at the start
        const [start, half] = [trQuery(eng, from, cur, 4), trQuery(eng, mid, cur, 4)];
        const share = (phiTime(from, 90, 4) - phiTime(to, 90, 4)) / phiTime(mid, 90, 4);
        const [home, away] = exactRemainingXg(half);
        const goals =
          (home * start.bayesian_multiplier_home) / half.bayesian_multiplier_home +
          (away * start.bayesian_multiplier_away) / half.bayesian_multiplier_away;
        expect(holdScoreSurvival(eng, from, to, cur, 4)).toBeCloseTo(Math.exp(-goals * share), 4);
      }
    }
  }
  expect(holdScoreSurvival(ENGINE, 70, 70, at(1), 4)).toBe(1);
});

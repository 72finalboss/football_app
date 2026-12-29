import { describe, expect, it } from "vitest";
import type { LiveTacticalStats } from "@/types/match";
import { xgKnown } from "./xg";

const stats = (over: Partial<LiveTacticalStats> = {}) =>
  ({ home_xg: 0, away_xg: 0, home_shots: 0, away_shots: 0, ...over }) as LiveTacticalStats;
const score = (home_goals = 0) => ({ home_goals, away_goals: 0 });

describe("whether a match's xG is known", () => {
  it("shows 0.00 only while nothing has happened", () => {
    expect(xgKnown(stats(), score())).toBe(true);
    expect(xgKnown(stats({ home_shots: 3 }), score())).toBe(false); // ESPN counts shots but sends no xG
    expect(xgKnown(stats(), score(1))).toBe(false); // a feed with the score only
  });

  it("shows measured xG, also when one side has none", () => {
    expect(xgKnown(stats({ home_shots: 3, away_xg: 0.1 }), score())).toBe(true);
  });
});

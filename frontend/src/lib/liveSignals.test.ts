import { describe, expect, it } from "vitest";
import type { MatchSummary } from "@/types/match";
import { liveSignals } from "./liveSignals";

const match = (id: string, status: string, upset: number, over: Partial<MatchSummary> = {}) =>
  ({
    match_id: id,
    mode: "external",
    status,
    radar: { upset_score: upset, late_goal_tension_10m: upset / 200, tactical_surge_mult: 1 + upset / 100 },
    ...over,
  }) as MatchSummary;

describe("the lobby's live signals", () => {
  const drawnFiveDaysAgo = match("old", "ft", 100);
  const abandoned = match("abandoned", "paused", 90, { called_off: "abandoned" });
  const replay = match("replay", "paused", 80, { mode: "replay" });

  it("come from the matches in play, however strong an old match's are", () => {
    const list = [drawnFiveDaysAgo, abandoned, replay, match("quiet", "live", 10), match("upset", "live", 70)];
    const signals = liveSignals(list);
    expect(signals?.biggestUpset.match_id).toBe("upset");
    expect(signals?.hottestTension.match_id).toBe("upset");
    expect(signals?.topSurge.match_id).toBe("upset");
  });

  it("come from replays and matches still to play when none is in play, never from one that is over", () => {
    expect(liveSignals([drawnFiveDaysAgo, abandoned, match("next", "pre_match", 0), replay])?.biggestUpset.match_id).toBe("replay");
    expect(liveSignals([drawnFiveDaysAgo, abandoned])).toBeNull();
    expect(liveSignals([])).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import type { LiveTacticalStats } from "@/types/match";
import { bayesianSummary } from "./panels";

const line = (stats: Partial<LiveTacticalStats>, minute = 60) => {
  const none = { home_xg: 0, away_xg: 0, home_shots: 0, away_shots: 0, home_sot: 0, away_sot: 0, home_possession: 50, away_possession: 50, home_corners: 0, away_corners: 0, home_shots_10m: 0, away_shots_10m: 0, home_xg_5m_decay: 0, away_xg_5m_decay: 0, home_xg_15m_decay: 0, away_xg_15m_decay: 0, home_box_shots_15m: 0, away_box_shots_15m: 0, home_field_tilt_15m: null };
  const s = bayesianSummary(1.5, 1.2, minute, { ...none, ...stats }, "Home", "Away", 90, 0);
  expect(s.signal_summary_vi.includes("xG")).toBe(s.signal_summary_en.includes("xG"));
  return s.signal_summary_en;
};

// the same cases as the backend's test_tempo_line_only_claims_what_the_feed_and_the_numbers_show
describe("bayesianSummary: only claims what the feed and the numbers show", () => {
  it("names xG when the feed has it, and shot counts when it does not", () => {
    expect(line({ home_xg: 2, away_xg: 0.1 })).toMatch(/outperforming.*live xG/);
    expect(line({ home_shots: 20, home_sot: 9, away_shots: 1 })).toMatch(/outperforming.*live shot counts/);
  });
  it("says nobody outperforms when both rates are below the pre-match ones", () => {
    for (const quiet of [line({ home_xg: 0.1, away_xg: 0.02 }, 85), line({ home_xg: 0.02, away_xg: 0.1 }, 85)]) {
      expect(quiet).toMatch(/Home -.*Away -/);
      expect(quiet).not.toMatch(/outperforming|superior/);
    }
  });
});

import { describe, expect, it } from "vitest";
import { formatDataDate, isWeakPrior, priorSourceLabel, priorTagText, priorTagTitle } from "./priorProvenance";

describe("prior provenance tag", () => {
  it("formats data dates per language", () => {
    expect(formatDataDate("2026-12-03", "vi")).toBe("03/12/2026");
    expect(formatDataDate("2026-12-03", "en")).toBe("3 Dec 2026");
    expect(formatDataDate("not a date", "en")).toBe("not a date");
  });

  it("shows the source with its results date, and the cup date only in the tooltip", () => {
    const prior = { source: "club_elo_glm" as const, results_through: "2026-12-13", cup_results_through: "2026-05-30" };
    expect(priorTagText(prior, "en")).toBe("club Elo×GLM · to 13 Dec 2026");
    expect(priorTagText(prior, "vi")).toBe("Elo×GLM CLB · đến 13/12/2026");
    expect(priorTagTitle(prior, "en").split("\n")).toEqual([
      "Pre-match goal rates: Club Elo × GLM ratings (league results before kick-off)",
      "Results up to 13 Dec 2026",
      "European cup results up to 30 May 2026",
    ]);
  });

  it("leaves the date out when the source has none and flags the fallback", () => {
    const prior = { source: "fallback" as const, results_through: null, cup_results_through: null };
    expect(priorTagText(prior, "en")).toBe("average");
    expect(priorTagTitle(prior, "vi").split("\n")).toHaveLength(1);
    expect(isWeakPrior(prior)).toBe(true);
    expect(isWeakPrior({ ...prior, source: "standings" })).toBe(false);
  });

  it("labels known sources and shows unknown ledger keys as stored", () => {
    expect(priorSourceLabel("club_cup_only", "en")).toBe("cup-only rating");
    expect(priorSourceLabel("legacy_source", "vi")).toBe("legacy_source");
  });
});

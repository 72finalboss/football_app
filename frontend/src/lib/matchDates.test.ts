import { describe, expect, it } from "vitest";
import type { KeyValueStorage } from "@/lib/local/store";
import type { MatchSummary } from "@/types/match";
import { byKickoff, dayOf, DEFAULT_DATES, kickoffText, loadMatchDates, saveMatchDates, sinceOf } from "./matchDates";

function memory(): KeyValueStorage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}

const match = (id: string, kickoff: string | null, over: Partial<MatchSummary> = {}) =>
  ({ match_id: id, mode: kickoff ? "external" : "replay", status: "ft", kickoff, ...over }) as MatchSummary;

describe("how far back the lobby goes", () => {
  const now = new Date(2026, 11, 24, 22, 13); // on this device's clock

  it("counts whole days on this device's calendar", () => {
    expect(sinceOf(0, now)).toEqual(new Date(2026, 11, 24));
    expect(sinceOf(7, now)).toEqual(new Date(2026, 11, 17));
    expect(sinceOf(30, now)).toEqual(new Date(2026, 10, 24));
    expect(sinceOf("2026-12-01", now)).toEqual(new Date(2026, 11, 1));
    expect(sinceOf("all", now)).toBeNull();
    expect(dayOf(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });

  it("puts matches in play first, then the next and the last played (or by date), then replays", () => {
    const list = [
      match("replay", null),
      match("old", "2026-12-20T15:00:00Z"),
      match("later", "2027-01-02T15:00:00Z", { status: "pre_match" }),
      match("next", "2026-12-26T15:00:00Z", { status: "pre_match" }),
      match("last", "2026-12-23T15:00:00Z"),
      match("playing", "2026-12-21T15:00:00Z", { status: "live" }),
    ];
    const ids = (order: "newest" | "oldest") => byKickoff(list, order, now).map((m) => m.match_id);
    expect(ids("newest")).toEqual(["playing", "next", "later", "last", "old", "replay"]);
    expect(ids("oldest")).toEqual(["playing", "old", "last", "next", "later", "replay"]);
    expect(list[0].match_id).toBe("replay"); // the list itself is left as it was
  });

  it("does not list a match that was never played as the next one", () => {
    const at = (hours: number) => new Date(now.getTime() + hours * 3_600_000).toISOString();
    const list = [
      match("postponed", at(-5 * 24), { status: "pre_match" }),
      match("abandoned", at(-26), { status: "paused", called_off: "abandoned" }),
      match("cancelled", at(10), { status: "pre_match", called_off: "cancelled" }), // days ahead, often
      match("last", at(-24)),
      match("next", at(20), { status: "pre_match" }),
      match("due", at(-1), { status: "pre_match" }), // its kick-off is late, or the feed is
    ];
    expect(byKickoff(list, "newest", now).map((m) => m.match_id)).toEqual([
      "due", "next", "cancelled", "last", "abandoned", "postponed",
    ]);
  });

  it("writes the kick-off day, with the year only when it is another one", () => {
    const at = new Date(2026, 11, 20, 22, 0);
    expect(kickoffText(at.toISOString(), "vi", now)).toBe("20/12 22:00");
    expect(kickoffText(at.toISOString(), "en", now)).toBe("20 Dec 22:00");
    expect(kickoffText(new Date(2025, 4, 31, 2, 5).toISOString(), "vi", now)).toBe("31/05/2025 02:05");
  });

  it("remembers the choice on this device, and falls back on a broken one", () => {
    const storage = memory();
    expect(loadMatchDates(storage)).toEqual(DEFAULT_DATES);
    for (const range of [0, 30, "all", "2026-12-01"]) {
      saveMatchDates({ range, order: "oldest" }, storage);
      expect(loadMatchDates(storage)).toEqual({ range, order: "oldest" });
    }
    for (const bad of ["not json", '{"range":-4}', '{"range":"2026-13-45"}', '{"range":"soon","order":"up"}', "null"]) {
      storage.setItem("liveprob.matchDates.v1", bad);
      expect(loadMatchDates(storage)).toEqual(DEFAULT_DATES);
    }
    expect(loadMatchDates(null)).toEqual(DEFAULT_DATES);
  });
});

import { describe, expect, it } from "vitest";
import { FOLLOW_DAYS, FollowList, MAX_FOLLOWS } from "./follows";
import type { KeyValueStorage } from "./store";

function memory(): KeyValueStorage & { map: Map<string, string> } {
  const map = new Map<string, string>();
  return {
    map,
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}

describe("the ESPN matches this device follows", () => {
  it("keeps them across reloads, once each, a re-follow counting as new", () => {
    const storage = memory();
    let now = new Date("2026-12-19T12:00:00Z");
    const follows = new FollowList(storage, () => now);
    follows.add(["espn-1", "espn-2"]);
    now = new Date("2026-12-19T13:00:00Z");
    follows.add(["espn-1"]);
    const reloaded = new FollowList(storage, () => now);
    expect(reloaded.ids()).toEqual(["espn-2", "espn-1"]);
    expect(reloaded.has("espn-2")).toBe(true);
    reloaded.remove("espn-2");
    expect(new FollowList(storage, () => now).ids()).toEqual(["espn-1"]);
  });

  it(`keeps at most ${MAX_FOLLOWS}, the oldest dropped`, () => {
    const follows = new FollowList(memory());
    follows.add(Array.from({ length: MAX_FOLLOWS + 3 }, (_, i) => `espn-${i}`));
    const ids = follows.ids();
    expect(ids).toHaveLength(MAX_FOLLOWS);
    expect(ids[0]).toBe("espn-3");
  });

  it(`forgets a follow ${FOLLOW_DAYS} days after it was added`, () => {
    const storage = memory();
    let now = new Date("2026-12-19T12:00:00Z");
    const follows = new FollowList(storage, () => now);
    follows.add(["espn-old"]);
    now = new Date("2026-12-21T12:00:00Z");
    follows.add(["espn-new"]);
    now = new Date(Date.parse("2026-12-19T12:00:00Z") + FOLLOW_DAYS * 86_400_000 + 1000);
    expect(follows.ids()).toEqual(["espn-new"]);
  });

  it("ignores a corrupted entry and works without storage", () => {
    const storage = memory();
    storage.setItem("liveprob.follows.v1", "{not json");
    expect(new FollowList(storage).ids()).toEqual([]);
    storage.setItem("liveprob.follows.v1", JSON.stringify([{ matchId: 7 }, "x", null]));
    expect(new FollowList(storage).ids()).toEqual([]);
    const none = new FollowList(null);
    none.add(["espn-1"]);
    expect(none.ids()).toEqual([]);
  });
});

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { MatchFullStateResponse, MatchSeed } from "@/types/match";
import { shotGeometryXg } from "@/lib/offline/engine";
import { MatchSnapshot } from "@/lib/offline/match";
import { LocalMatches, TICK_MS, type Clock } from "./controller";
import { customMatch, replayOf, sandboxOf } from "./seeds";
import { MAX_LOCAL_MATCHES, createLocalStore, type KeyValueStorage } from "./store";
import type { LocalMatch } from "./types";

const replay = JSON.parse(
  readFileSync(fileURLToPath(new URL("../offline/__fixtures__/replay.json", import.meta.url)), "utf-8")
) as {
  seeds: MatchSeed[];
  snapshots: { match_id: string; minute: number; output: { full_state: MatchFullStateResponse } }[];
};

function sent(id: string): MatchSeed {
  const s = replay.seeds.find((x) => x.summary.match_id === id);
  if (!s) throw new Error(`no seed ${id}`);
  return JSON.parse(JSON.stringify(s)) as MatchSeed;
}

/** localStorage stand-in; `capacity` (characters over all values) makes it throw like a full browser storage. */
class MemoryStorage implements KeyValueStorage {
  readonly map = new Map<string, string>();
  constructor(private readonly capacity = Infinity) {}
  get length() {
    return this.map.size;
  }
  key(i: number) {
    return [...this.map.keys()][i] ?? null;
  }
  getItem(k: string) {
    return this.map.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    const used = [...this.map].reduce((n, [key, val]) => n + (key === k ? 0 : val.length), 0);
    if (used + v.length > this.capacity) throw new DOMException("full", "QuotaExceededError");
    this.map.set(k, v);
  }
  removeItem(k: string) {
    this.map.delete(k);
  }
}

class FakeClock implements Clock {
  t = Date.parse("2026-12-19T10:00:00Z");
  private timers = new Map<number, () => void>();
  private next = 1;
  setInterval(fn: () => void) {
    const id = this.next++;
    this.timers.set(id, fn);
    return id;
  }
  clearInterval(h: unknown) {
    this.timers.delete(h as number);
  }
  now() {
    return this.t;
  }
  get running() {
    return this.timers.size;
  }
  advance(ms: number) {
    for (let elapsed = 0; elapsed + TICK_MS <= ms; elapsed += TICK_MS) {
      this.t += TICK_MS;
      for (const fn of [...this.timers.values()]) fn();
    }
  }
}

function setup(storage = new MemoryStorage()) {
  const clock = new FakeClock();
  const matches = new LocalMatches(createLocalStore(storage), clock);
  return { storage, clock, matches };
}

const NOW = "2026-12-19T10:00:00.000Z";

function custom(id = "local-aaaaaaaaaaaa"): LocalMatch {
  return customMatch(
    { home_team: "Rivertown", away_team: "Hillford", initial_minute: 30, home_goals: 1, lambda_home_pre: 1.5, lambda_away_pre: 1.1 },
    id,
    NOW
  );
}

describe("a custom match on the device", () => {
  it("starts as the backend made it", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const fs = matches.fullState(m.id)!;
    expect(fs.match).toMatchObject({
      match_id: m.id,
      mode: "custom",
      status: "paused",
      current_minute: 30,
      state: { home_goals: 1, away_goals: 0 },
      headline_en: "λ₀ = (1.50, 1.10) · Live Exact Scoreline forecast & tap-on-pitch shot logger!",
      auto_polling_seconds: null,
    });
    expect(fs.events).toHaveLength(1);
  });

  it("adds a goal and undoes it with VAR", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const before = matches.fullState(m.id)!;
    const after = matches.addEvent(m.id, { type: "goal", team: "away", player: "  " })!;
    expect(after.match.state.away_goals).toBe(1);
    expect(after.match.var_rollback_depth).toBe(1);
    expect(after.events.at(-1)).toMatchObject({ minute: 30, added_minute: 0, team: "away", player: "Hillford" });
    expect(after.match.probabilities.home_win).toBeLessThan(before.match.probabilities.home_win);

    const undone = matches.varRollback(m.id, "Offside")!;
    expect(undone.match.state).toEqual(before.match.state);
    expect(undone.match.probabilities).toEqual(before.match.probabilities);
    expect(undone.match).toMatchObject({ var_rollback_depth: 0, var_rollback_count: 1 });
    expect(undone.match.last_var_notice_en).toBe(
      "VAR Rollback (Offside): overturned Goal HIL (30') — restored exact score, xG counter & matrix."
    );
    expect(matches.varRollback(m.id)).toBeNull();
  });

  it("keeps the score it started with when a goal is added at 0'", () => {
    const { matches } = setup();
    const m = customMatch({ home_team: "Rivertown", away_team: "Hillford", home_goals: 2 }, "local-cccccccccccc", NOW);
    matches.add(m);
    expect(matches.fullState(m.id)!.match.state).toMatchObject({ home_goals: 2, away_goals: 0 });
    expect(matches.addEvent(m.id, { type: "goal", team: "away" })!.match.state).toMatchObject({ home_goals: 2, away_goals: 1 });
    expect(matches.varRollback(m.id)!.match.state).toMatchObject({ home_goals: 2, away_goals: 0 });
  });

  it("logs a tapped shot with the fitted shot model", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const fs = matches.addShot(m.id, { team: "home", player: "A. Vance", x: 92, y: 51, outcome: "goal" })!;
    const geo = shotGeometryXg(92, 51, "home", {});
    expect(fs.match.state.home_goals).toBe(2);
    expect(fs.match.live_stats.home_shots).toBe(1);
    expect(fs.match.live_stats.home_xg).toBeCloseTo(geo.xg, 6);
    expect(fs.events.at(-1)?.detail_en).toBe(`xG ${geo.xg.toFixed(2)} (${geo.distance_m.toFixed(1)}m)`);
  });

  it("takes statistics, a knockout set-up and a line-up", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const stats = { ...matches.fullState(m.id)!.match.live_stats, home_xg: 1.4, home_shots: 9 };
    expect(matches.updateStats(m.id, stats)!.match.live_stats).toMatchObject({ home_xg: 1.4, home_shots: 9 });
    const ko = { enabled: true, is_two_leg: true, first_leg_home_goals: 0, first_leg_away_goals: 2, home_penalty_skill: 0.5 };
    expect(matches.updateKnockout(m.id, ko)!.match.knockout).toEqual(ko);
    expect(matches.analytics(m.id)!.knockout.enabled).toBe(true);
    const lab = matches.updateRoster(m.id, {
      csv_text: "home,A. Vance,FW,true\nhome,J. Okafor,FW,false\naway,L. Brandt,FW,true\naway,R. Lind,MF,false",
    })!;
    expect(lab.on_pitch_roster.map((p) => p.name)).toContain("A. Vance");
    expect(lab.bench_roster.map((p) => p.name)).toContain("J. Okafor");
    expect(matches.updateRoster(m.id, { csv_text: "no players here" })).toBeNull(); // nothing readable: unchanged
    expect(matches.coachLab(m.id, "home")!.on_pitch_roster.map((p) => p.name)).toContain("A. Vance");
  });
});

describe("statistics corrected by hand", () => {
  it("are added to the running numbers: a later shot counts on top, and undoing it leaves them", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const now = matches.fullState(m.id)!.match.live_stats;
    matches.updateStats(m.id, { ...now, home_shots: now.home_shots + 3, home_possession: 60, away_possession: 40 });
    matches.control(m.id, "seek", { minute: 40 });
    const shot = matches.addShot(m.id, { team: "home", x: 92, y: 51, outcome: "saved" })!.match.live_stats;
    expect(shot).toMatchObject({ home_shots: now.home_shots + 4, home_sot: now.home_sot + 1, home_possession: 60, away_possession: 40 });
    const undone = matches.varRollback(m.id)!.match.live_stats;
    expect(undone).toMatchObject({ home_shots: now.home_shots + 3, home_possession: 60 });
    // the minutes before the correction are as they were
    expect(matches.control(m.id, "seek", { minute: 20 })!.match.live_stats.home_shots).toBe(now.home_shots);
  });

  it("go on with a replay's own numbers, and are gone when set back to them", () => {
    const { matches } = setup();
    const r = replayOf(sent("sb-3869685"), NOW);
    matches.add(r);
    const plain = (minute: number) => matches.control(r.id, "seek", { minute })!.match.live_stats;
    const later = plain(100);
    const now = plain(78);
    expect(later.away_shots).toBeGreaterThan(now.away_shots);
    expect(matches.updateStats(r.id, { ...now, away_shots: now.away_shots + 2 })!.match.live_stats.away_shots).toBe(now.away_shots + 2);
    expect(plain(100).away_shots).toBe(later.away_shots + 2);
    plain(78);
    matches.updateStats(r.id, now);
    expect(matches.get(r.id)!.seed.statsEdits).toEqual([]);
    expect(plain(100)).toEqual(later);
  });

  it("each count from their own minute, whatever the order they were made in", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    const at = (minute: number) => matches.control(m.id, "seek", { minute })!.match.live_stats;
    const seen = (minute: number) => [at(minute).home_shots, at(minute).home_corners, at(minute).home_xg];
    matches.updateStats(m.id, { ...at(40), home_shots: 3 });
    matches.updateStats(m.id, { ...at(60), home_xg: 1.5 });
    matches.updateStats(m.id, { ...at(50), home_corners: 2 });
    expect([39, 45, 55, 65].map(seen)).toEqual([[0, 0, 0], [3, 0, 0], [3, 2, 0], [3, 2, 1.5]]);

    // a goal at 50' drops the one made at 60', as the match goes on from there; undoing the goal brings it back
    at(50);
    matches.addEvent(m.id, { type: "goal", team: "away" });
    expect(seen(65)).toEqual([3, 2, 0]);
    matches.varRollback(m.id);
    expect([39, 45, 55, 65].map(seen)).toEqual([[0, 0, 0], [3, 0, 0], [3, 2, 0], [3, 2, 1.5]]);

    // a shot drops none, so undoing it brings none back
    at(50);
    matches.addShot(m.id, { team: "away", x: 8, y: 50, outcome: "saved" });
    expect(seen(65)).toEqual([3, 2, 1.5]);
    matches.updateStats(m.id, { ...at(60), home_xg: 0 });
    matches.varRollback(m.id);
    expect(seen(65)).toEqual([3, 2, 0]);
  });

  it("a shot logged in a sandbox is added to the feed's figures", () => {
    const { matches } = setup();
    const sb = sandboxOf(sent("fixture-feed-live"), "local-abababababab", NOW);
    matches.add(sb);
    const feed = matches.fullState(sb.id)!.match.live_stats;
    const after = matches.addShot(sb.id, { team: "home", x: 92, y: 51, outcome: "off_target" })!.match.live_stats;
    expect(after).toMatchObject({
      home_shots: feed.home_shots + 1,
      home_sot: feed.home_sot,
      away_shots: feed.away_shots,
      home_corners: feed.home_corners,
      home_possession: feed.home_possession,
    });

    // at every minute from its own on, until it is undone (the feed counted 8 shots at 60', 10 at 67')
    const homeShots = (minute: number) => matches.control(sb.id, "seek", { minute })!.match.live_stats.home_shots;
    expect([80, 75, 66].map(homeShots)).toEqual([11, 11, 8]);

    // one logged earlier is one more in the feed's later figures as well, and drops no later shot
    homeShots(50);
    matches.addShot(sb.id, { team: "home", x: 92, y: 51, outcome: "saved" });
    expect([80, 66, 50, 49].map(homeShots)).toEqual([12, 9, 7, 6]);
    homeShots(85);
    expect(matches.analytics(sb.id)!.shots).toHaveLength(2);
    matches.addShot(sb.id, { team: "home", x: 92, y: 51, outcome: "saved" });
    expect([85, 84].map(homeShots)).toEqual([13, 12]);
    matches.varRollback(sb.id);
    matches.varRollback(sb.id);
    expect([80, 66, 50].map(homeShots)).toEqual([11, 8, 6]);
    matches.varRollback(sb.id);
    expect([80, 75, 66].map(homeShots)).toEqual([10, 10, 8]);
  });
});

describe("playback on the device", () => {
  it("plays at 0.4 minutes per second x speed, only while open, and stops at full time", () => {
    const { matches, clock } = setup();
    const m = custom();
    matches.add(m);
    matches.control(m.id, "play", { speed: 5 });
    expect(clock.running).toBe(0); // nobody has it open
    const seen: number[] = [];
    const stop = matches.subscribe(m.id, (fs) => seen.push(fs.match.current_minute));
    expect(clock.running).toBe(1);
    clock.advance(3 * TICK_MS);
    expect(seen).toEqual([32, 34, 36]);
    matches.control(m.id, "seek", { minute: 200 });
    expect(matches.get(m.id)!.seed.summary).toMatchObject({ status: "ft" });
    expect(clock.running).toBe(0);
    matches.control(m.id, "play");
    expect(matches.get(m.id)!.seed.summary).toMatchObject({ current_minute: 0, status: "live" });
    const end = m.seed.summary.total_minutes + m.seed.summary.added_time;
    matches.control(m.id, "seek", { minute: end - 1 });
    matches.control(m.id, "play");
    clock.advance(TICK_MS);
    expect(matches.get(m.id)!.seed.summary).toMatchObject({ current_minute: end, status: "ft" });
    stop();
  });

  it("resets to the match as it was made, keeping the speed", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    matches.control(m.id, "speed", { speed: 10 });
    matches.control(m.id, "seek", { minute: 70 });
    matches.addEvent(m.id, { type: "red_card", team: "home" });
    const reset = matches.control(m.id, "reset")!;
    expect(reset.match).toMatchObject({ current_minute: 30, status: "paused", playback_speed: 10, var_rollback_depth: 0 });
    expect(reset.match.state).toEqual({ home_goals: 1, away_goals: 0, home_reds: 0, away_reds: 0 });
  });

  it("plays a finished match again from 0-0, and resets a finished sandbox to full time", () => {
    const live = sent("fixture-feed-live");
    const { matches, clock } = setup();
    const { current_minute: end } = live;
    const done: MatchSeed = { ...live, total_minutes: end - 4, added_time: 4, summary: { ...live.summary, status: "ft" } };
    const sb = sandboxOf(done, "local-dddddddddddd", NOW);
    matches.add(sb);
    const final = matches.fullState(sb.id)!.match;
    expect(final.status).toBe("ft");
    const stop = matches.subscribe(sb.id, () => {});
    matches.control(sb.id, "play");
    clock.advance(TICK_MS);
    const early = matches.fullState(sb.id)!.match;
    expect(early.current_minute).toBeLessThan(1);
    expect(early.state).toEqual({ home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 });
    expect(early.live_stats.home_shots).toBe(0);
    const reset = matches.control(sb.id, "reset")!.match;
    expect(reset).toMatchObject({ status: "ft", state: final.state, probabilities: final.probabilities });
    stop();
  });

  // the feed's score, red cards and statistics are of the minute the sandbox was copied at (67')
  it("sent back and forward, a sandbox shows each minute's score and statistics, and the feed's again at its minute", () => {
    const live = sent("fixture-feed-live");
    const { matches } = setup();
    const sb = sandboxOf(live, "local-eeeeeeeeeeee", NOW);
    matches.add(sb);
    const copied = matches.fullState(sb.id)!.match;
    const at = (minute: number) => matches.control(sb.id, "seek", { minute })!.match;

    const start = at(0);
    expect(start.state).toEqual({ home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 });
    expect(start.live_stats.home_shots).toBe(0);
    for (const ev of matches.get(sb.id)!.seed.allEvents.filter((e) => e.type === "goal")) {
      const key = ev.team === "home" ? "home_goals" : "away_goals";
      expect(at(ev.minute + 0.5).state[key]).toBe(at(ev.minute - 0.5).state[key] + 1);
    }
    const again = at(copied.current_minute);
    expect(again.state).toEqual(copied.state);
    expect(again.live_stats).toEqual(copied.live_stats);
    expect(again.probabilities).toEqual(copied.probabilities);
  });

  it("shows a goal from its minute on, also in a sandbox that had been sent back before it", () => {
    const { matches } = setup();
    const sb = sandboxOf(sent("fixture-feed-live"), "local-121212121212", NOW);
    matches.add(sb);
    const copied = matches.fullState(sb.id)!.match.state;
    const at = (minute: number) => matches.control(sb.id, "seek", { minute })!.match.state;
    at(60);
    at(75);
    matches.addEvent(sb.id, { type: "goal", team: "home" });
    expect(at(70)).toEqual(copied);
    expect(at(80)).toEqual({ ...copied, home_goals: copied.home_goals + 1 });
  });

  it("goes on from an earlier minute when a goal is logged there: the feed's later figures never come", () => {
    const live = sent("fixture-feed-live");
    const { matches } = setup();
    const sb = sandboxOf(live, "local-ffffffffffff", NOW);
    matches.add(sb);
    const copied = matches.fullState(sb.id)!.match;
    const at60 = matches.control(sb.id, "seek", { minute: 60 })!.match;
    matches.control(sb.id, "seek", { minute: 1 });
    const scored = matches.addEvent(sb.id, { type: "goal", team: "away" })!.match;
    expect(scored.state).toEqual({ home_goals: 0, away_goals: 1, home_reds: 0, away_reds: 0 });
    expect(matches.control(sb.id, "seek", { minute: copied.current_minute })!.match.state).toEqual(scored.state);

    // undone: the match as it was copied is there again
    matches.control(sb.id, "seek", { minute: 1 });
    expect(matches.varRollback(sb.id)!.match.state).toEqual({ home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 });
    const again = matches.control(sb.id, "seek", { minute: copied.current_minute })!.match;
    expect(again).toMatchObject({ state: copied.state, live_stats: copied.live_stats });
    expect(matches.control(sb.id, "seek", { minute: 60 })!.match).toMatchObject({ state: at60.state, live_stats: at60.live_stats });
  });

  it("previews a later minute with the goals the match has by then", () => {
    const { matches } = setup();
    const r = replayOf(sent("sb-3869685"), NOW);
    matches.add(r);
    matches.control(r.id, "seek", { minute: 0 });
    expect(matches.query(r.id, { minute: 30 })!.state).toMatchObject({ home_goals: 1, away_goals: 0 });
    expect(matches.query(r.id, { minute: 85 })!.state).toMatchObject({ home_goals: 2, away_goals: 2 });
    expect(matches.fullState(r.id)!.match).toMatchObject({ current_minute: 0, state: { home_goals: 0, away_goals: 0 } });
  });

  it("shows a goal logged between two tenths of a minute at once", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    for (const minute of [45.16, 93.6]) {
      matches.control(m.id, "seek", { minute });
      const before = matches.fullState(m.id)!.match.state.away_goals;
      expect(matches.addEvent(m.id, { type: "goal", team: "away" })!.match.state.away_goals).toBe(before + 1);
    }
  });

  it("a replay's later shots go with its later goals, and stay with them, until the change is undone", () => {
    const { matches } = setup();
    const r = replayOf(sent("sb-3869685"), NOW); // WC 2022 final from 78' (2-0), before Mbappe's 80' and 81'
    matches.add(r);
    const at = (minute: number) => {
      const { state, live_stats } = matches.control(r.id, "seek", { minute })!.match;
      return { state, live_stats, shots: matches.analytics(r.id)!.shots };
    };
    const real = at(85);
    const early = at(78);
    expect(real.state).toMatchObject({ home_goals: 2, away_goals: 2 });

    // a goal or red card: the match goes on from there, without what came later in it
    for (const type of ["goal", "red_card"] as const) {
      at(78);
      matches.addEvent(r.id, { type, team: "home" });
      const now = at(85);
      expect(now.state).toMatchObject({ home_goals: type === "goal" ? 3 : 2, away_goals: 0 });
      expect(now.shots).toEqual(early.shots);
      expect(now.live_stats).toMatchObject({ away_shots: early.live_stats.away_shots, away_xg: early.live_stats.away_xg });
      matches.varRollback(r.id);
      expect(at(85)).toEqual(real);
    }

    at(78);
    matches.addShot(r.id, { team: "home", x: 92, y: 51, outcome: "goal" });
    expect(at(85)).toMatchObject({ state: { home_goals: 3, away_goals: 0 }, shots: { length: early.shots.length + 1 } });
    matches.varRollback(r.id);

    // any other shot is only added
    at(78);
    matches.addShot(r.id, { team: "away", x: 8, y: 50, outcome: "saved" });
    const now = at(85);
    expect(now.state).toEqual(real.state);
    expect(now.shots).toHaveLength(real.shots.length + 1);
    expect(now.live_stats.away_shots).toBe(real.live_stats.away_shots + 1);
    matches.varRollback(r.id);
    expect(at(85)).toEqual(real);
  });

  it("keeps a goal and its shot together, also in stoppage time", () => {
    const { matches } = setup();
    const m = custom();
    matches.add(m);
    matches.control(m.id, "seek", { minute: 93.4 });
    matches.addShot(m.id, { team: "away", x: 8, y: 50, outcome: "goal" }); // a goal at 90+3'
    matches.control(m.id, "seek", { minute: 93 });
    const state = matches.addEvent(m.id, { type: "goal", team: "home" })!.match.state;
    expect(state).toMatchObject({ home_goals: 2, away_goals: 1 });
    expect(matches.analytics(m.id)!.shots).toHaveLength(1);
  });

  it("saves a playing match's minute every few seconds and when it is closed", () => {
    const storage = new MemoryStorage();
    const { matches, clock } = setup(storage);
    const m = custom();
    matches.add(m);
    matches.control(m.id, "play");
    const stop = matches.subscribe(m.id, () => {});
    clock.advance(2 * TICK_MS);
    const reread = () => createLocalStore(storage).load(m.id)!.seed.summary.current_minute;
    expect(reread()).toBe(30); // saved when it started playing, not at each tick
    clock.advance(3 * TICK_MS);
    expect(reread()).toBeCloseTo(32, 6); // 5 s after
    clock.advance(TICK_MS);
    expect(reread()).toBeCloseTo(32, 6);
    stop();
    expect(reread()).toBeCloseTo(32.4, 6); // closed
  });
});

describe("a sandbox of a live match", () => {
  it("shows exactly what the live match showed when it was copied, then changes only itself", () => {
    const live = sent("fixture-feed-live");
    const server = replay.snapshots.find((c) => c.match_id === "fixture-feed-live" && c.minute === 67)!.output.full_state;
    const { matches } = setup();
    const sb = sandboxOf(live, "local-bbbbbbbbbbbb", NOW);
    matches.add(sb);
    expect(sb.origin).toEqual({ matchId: "fixture-feed-live", minute: 67, copiedAt: NOW });
    const fs = matches.fullState(sb.id)!;
    expect(fs.match).toMatchObject({ match_id: sb.id, status: "paused", auto_polling_seconds: null });
    expect(fs.ribbon).toEqual(server.ribbon);
    expect(fs.current_query.probabilities).toEqual(server.current_query.probabilities);
    expect(fs.match.state).toEqual(server.match.state);

    const after = matches.addEvent(sb.id, { type: "goal", team: "away" })!;
    expect(after.match.state.away_goals).toBe(server.match.state.away_goals + 1);
    expect(sent("fixture-feed-live")).toEqual(live); // the data it was copied from is untouched
  });

  it("applies a substitution to the match's scoring rates", () => {
    const { matches } = setup();
    const r = replayOf(sent("sb-3943043"), NOW);
    matches.add(r);
    const roster = matches.coachLab(r.id, "home")!;
    const out = roster.on_pitch_roster.find((p) => p.position !== "GK")!;
    const inn = roster.bench_roster.find((p) => p.position !== "GK")!;
    const req = { side: "home" as const, player_out_id: out.player_id, player_in_id: inn.player_id };
    const preview = matches.simulateSwap(r.id, req)!;
    expect(matches.get(r.id)!.seed.substitutions).toHaveLength(r.seed.substitutions.length);
    matches.simulateSwap(r.id, { ...req, apply_to_match: true });
    const after = matches.get(r.id)!.seed;
    expect(after.substitutions.at(-1)).toMatchObject({ team: "home", player_out: out.name, player_in: inn.name });
    expect(after.rateMult.home).toBeCloseTo(preview.attack_mult, 4);
    expect(after.rateMult.away).toBeCloseTo(preview.defense_mult, 4);
    // the substitute is on, and whoever went off cannot be brought back
    const lab = matches.coachLab(r.id, "home")!;
    expect(lab.on_pitch_roster.map((p) => p.name)).toContain(inn.name);
    expect(lab.on_pitch_roster).toHaveLength(roster.on_pitch_roster.length);
    expect(lab.bench_roster.map((p) => p.name)).not.toContain(out.name);
    expect(lab.bench_roster.every((p) => !p.is_starter && p.minutes_played === 0)).toBe(true);
  });
});

/** The app opened on a device that has `match` in its storage. */
function saved(match: { id: string; [older: string]: unknown }) {
  const storage = new MemoryStorage();
  storage.setItem(`liveprob.local.v1:${match.id}`, JSON.stringify(match));
  return setup(storage);
}

describe("keeping matches on the device", () => {
  it("survives a reload", () => {
    const { storage, matches } = setup();
    const m = custom();
    matches.add(m);
    matches.addEvent(m.id, { type: "goal", team: "away" });
    const reloaded = new LocalMatches(createLocalStore(storage), new FakeClock());
    expect(reloaded.fullState(m.id)!.match.state.away_goals).toBe(1);
    expect(reloaded.varRollback(m.id)!.match.state.away_goals).toBe(0);
  });

  it("goes on with a match an older version saved: one correction, not a list, in it and in its undo points", () => {
    const m = custom();
    const { shots, manualStateOverride, manualStatsOverride } = m.seed;
    const statsEdits = { from: 30, delta: { home_shots: 2 } };
    const undoPoint = { labelVi: "", labelEn: "", events: [], shots, manualStateOverride, manualStatsOverride, statsEdits };
    const { matches } = saved({ ...m, seed: { ...m.seed, statsEdits }, varCheckpoints: [undoPoint] });
    const at = (minute: number) => matches.control(m.id, "seek", { minute })!.match.live_stats;
    matches.updateStats(m.id, { ...at(60), home_corners: 1 });
    expect(at(40)).toMatchObject({ home_shots: 2, home_corners: 0 });
    expect(at(65)).toMatchObject({ home_shots: 2, home_corners: 1 });
    const undone = matches.varRollback(m.id)!.match;
    expect(undone.state.home_goals).toBe(0);
    expect(undone.live_stats).toMatchObject({ home_shots: 2, home_corners: 1 });
  });

  it("keeps the past of a replay whose statistics an older version replaced, when a shot is logged in it", () => {
    const { matches } = setup();
    const r = replayOf(sent("sb-3869685"), NOW);
    const manualStatsOverride = new MatchSnapshot(r.seed).liveStats;
    matches.add({ ...r, seed: { ...r.seed, manualStatsOverride } });
    const before = matches.query(r.id, { minute: 40 });
    const shot = matches.addShot(r.id, { team: "home", x: 92, y: 51, outcome: "saved" })!.match.live_stats;
    expect(shot.home_shots).toBe(manualStatsOverride.home_shots + 1);
    expect(matches.query(r.id, { minute: 40 })).toEqual(before);
  });

  it("undoes a goal of an older version under a newer one, and keeps the feed's statistics", () => {
    const m = sandboxOf(sent("fixture-feed-live"), "local-aaaaaaaaaaaa", NOW);
    const { allEvents, shots, manualStateOverride, manualStatsOverride, statsHistory } = m.seed;
    // the older version cut no statistics after a goal, and its undo point does not mention them
    const undoPoint = { labelVi: "", labelEn: "", events: allEvents, shots, manualStateOverride, manualStatsOverride };
    const first = saved({ ...m, varCheckpoints: [undoPoint] }).matches;
    first.control(m.id, "seek", { minute: 30 });
    first.addEvent(m.id, { type: "goal", team: "home" });
    const now = first.get(m.id)!;
    expect(now.seed.statsHistory.length).toBeLessThan(statsHistory.length);
    // as the version in between saved it: the newer undo point holds what its goal cut, the older one is as it was
    const { matches } = saved({ ...now, varCheckpoints: [undoPoint, now.varCheckpoints[1]] });
    matches.varRollback(m.id);
    matches.varRollback(m.id);
    expect(matches.get(m.id)!.seed.statsHistory).toEqual(statsHistory);
  });

  it(`keeps at most ${MAX_LOCAL_MATCHES} matches, dropping the one changed least recently`, () => {
    const { storage, matches, clock } = setup();
    for (let i = 0; i < MAX_LOCAL_MATCHES; i++) {
      clock.t += 1000;
      const m = custom(`local-${String(i).padStart(12, "0")}`);
      matches.add({ ...m, updatedAt: new Date(clock.t).toISOString() });
    }
    matches.addEvent("local-000000000000", { type: "goal", team: "home" }); // now the most recent
    clock.t += 1000;
    const extra = custom("local-ffffffffffff");
    matches.add({ ...extra, updatedAt: new Date(clock.t).toISOString() });
    const kept = createLocalStore(storage).list().map((m) => m.id);
    expect(kept).toHaveLength(MAX_LOCAL_MATCHES);
    expect(kept).toContain("local-000000000000");
    expect(kept).not.toContain("local-000000000001");
  });

  it("makes room when storage is full, and keeps a match that cannot fit in memory", () => {
    const one = JSON.stringify(custom()).length;
    const storage = new MemoryStorage(Math.floor(one * 2.5));
    const { matches, clock } = setup(storage);
    for (const id of ["local-000000000001", "local-000000000002", "local-000000000003"]) {
      clock.t += 1000;
      matches.add({ ...custom(id), updatedAt: new Date(clock.t).toISOString() });
    }
    expect([...storage.map.keys()].map((k) => k.split(":")[1]).sort()).toEqual(["local-000000000002", "local-000000000003"]);
    expect(matches.unsaved.size).toBe(0);

    const tiny = new MemoryStorage(10);
    const t = setup(tiny);
    t.matches.add(custom());
    expect(t.matches.unsaved.has("local-aaaaaaaaaaaa")).toBe(true);
    expect(t.matches.fullState("local-aaaaaaaaaaaa")).not.toBeNull();
  });

  it("ignores what it cannot read", () => {
    const storage = new MemoryStorage();
    storage.setItem("liveprob.local.v1:local-broken", "{not json");
    storage.setItem("liveprob.local.v1:local-old", JSON.stringify({ id: "local-old" }));
    storage.setItem("other-app-key", "x");
    expect(createLocalStore(storage).list()).toEqual([]);
  });
});

// Replays the backend fixtures (backend/scripts/sync_offline_engine.py) through the offline engine: every number
// must match the Python engine within 1e-6, every string exactly.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type {
  ChainedScenarioStep,
  KnockoutConfig,
  LiveTacticalStats,
  MatchEvent,
  MatchStateSnapshot,
  MatchSummary,
  TeamSeasonStatsInput,
  TeamSide,
  MatchSeed,
} from "@/types/match";
import { convertSeasonStats, knockoutQualification, shotGeometryXg, trQuery, type EngineInputs } from "./engine";
import {
  MatchSnapshot,
  buildFullState,
  queryAtMinute,
  seedFromApi,
  type OfflineMatchSeed,
  type TrajectoryQueryParams,
} from "./match";
import { parseRosterCsv } from "./roster";
import { WhatIfNotUnderstood, parseWhatIfIntent, runChainedWhatIf } from "./whatIf";

const TOLERANCE = 1e-6;

interface EngineJson {
  lambda_home_pre: number;
  lambda_away_pre: number;
  total_minutes: number;
  live_stats: LiveTacticalStats | null;
}

interface Case<I> {
  input: I;
  output: unknown;
}

interface MatchSpec {
  match_id: string;
  /** "custom" when absent */
  mode?: MatchSummary["mode"];
  home_team: string;
  away_team: string;
  home_short: string;
  away_short: string;
  lambda_home_pre: number;
  lambda_away_pre: number;
  current_minute: number;
  total_minutes: number;
  added_time: number;
  events: (Omit<MatchEvent, "detail_vi" | "detail_en"> & Partial<MatchEvent>)[];
  live_stats: LiveTacticalStats;
  manual_state_override: MatchStateSnapshot | null;
}

/** The summary's match length and stoppage, as the backend sends them (known at the current minute). */
interface MatchClockJson {
  total_minutes: number;
  added_time: number;
}

interface Fixtures {
  query: Case<{ engine: EngineJson; minute: number; state: MatchStateSnapshot; added_time: number }>[];
  shot_xg: Case<{
    x: number;
    y: number;
    team: TeamSide;
    is_header: boolean;
    is_set_piece: boolean;
    is_penalty: boolean;
    under_pressure: boolean;
  }>[];
  what_if_parse: {
    input: {
      question: string;
      minute: number;
      state: MatchStateSnapshot;
      total_minutes: number;
      added_time: number;
      home_team: string;
      away_team: string;
      home_short: string;
      away_short: string;
    };
    scenario: unknown;
    not_understood: [string, string] | null;
  }[];
  strength: Case<{ home: TeamSeasonStatsInput; away: TeamSeasonStatsInput }>[];
  knockout: Case<{
    engine: EngineJson;
    minute: number;
    state: MatchStateSnapshot;
    added_time: number;
    knockout: KnockoutConfig;
  }>[];
  chain: Case<{
    engine: EngineJson;
    current_minute: number;
    state: MatchStateSnapshot;
    added_time: number;
    home_team: string;
    away_team: string;
    steps: ChainedScenarioStep[];
  }>[];
  match: Case<MatchSpec>[];
}

interface SnapshotCase {
  match_id: string;
  minute: number;
  output: {
    full_state: unknown;
    analytics: unknown;
    coach_home: unknown;
    coach_away: unknown;
    desk: unknown;
    scrubs: { params: TrajectoryQueryParams; output: unknown }[];
    swaps: { params: { side: TeamSide; player_out_id: string; player_in_id: string }; output: unknown }[];
  };
}

/** Whole matches as the backend keeps them (bundled replays, custom matches, feed matches) at several minutes. */
interface ReplayFixtures {
  /** as `GET /matches/{id}/seed` gives them */
  seeds: MatchSeed[];
  snapshots: SnapshotCase[];
  roster_csv: Case<{ csv: string; home_team: string; away_team: string }>[];
}

function readFixture<T>(name: string): T {
  return JSON.parse(readFileSync(fileURLToPath(new URL(`./__fixtures__/${name}`, import.meta.url)), "utf-8")) as T;
}

const fixtures = readFixture<Fixtures>("engine.json");
const replay = readFixture<ReplayFixtures>("replay.json");

function engineInputs(e: EngineJson): EngineInputs {
  return {
    lambdaHomePre: e.lambda_home_pre,
    lambdaAwayPre: e.lambda_away_pre,
    totalMinutes: e.total_minutes,
    liveStats: e.live_stats,
  };
}

/** Paths where `actual` differs from `expected` (numbers within TOLERANCE, everything else exactly, same keys). */
function differences(actual: unknown, expected: unknown, path = "$"): string[] {
  if (typeof expected === "number") {
    return typeof actual === "number" && Math.abs(actual - expected) <= TOLERANCE
      ? []
      : [`${path}: ${String(actual)} != ${expected}`];
  }
  if (expected === null || typeof expected !== "object") {
    return actual === expected ? [] : [`${path}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`];
  }
  if (Array.isArray(expected)) {
    if (!Array.isArray(actual)) return [`${path}: not an array`];
    if (actual.length !== expected.length) return [`${path}: length ${actual.length} != ${expected.length}`];
    return expected.flatMap((v, i) => differences(actual[i], v, `${path}[${i}]`));
  }
  if (actual === null || typeof actual !== "object" || Array.isArray(actual)) return [`${path}: not an object`];
  const act = actual as Record<string, unknown>;
  const exp = expected as Record<string, unknown>;
  const keys = new Set([...Object.keys(exp), ...Object.keys(act)]);
  return [...keys].flatMap((k) => {
    if (!(k in exp)) return act[k] === undefined ? [] : [`${path}.${k}: unexpected key`];
    if (!(k in act)) return [`${path}.${k}: missing`];
    return differences(act[k], exp[k], `${path}.${k}`);
  });
}

function expectParity(actual: unknown, expected: unknown): void {
  expect(differences(JSON.parse(JSON.stringify(actual)), expected).slice(0, 20)).toEqual([]);
}

function seedFromSpec(spec: MatchSpec, clock: MatchClockJson): OfflineMatchSeed {
  return {
    summary: {
      match_id: spec.match_id,
      mode: spec.mode ?? "custom",
      league_vi: "",
      league_en: "",
      home_team: spec.home_team,
      away_team: spec.away_team,
      home_short: spec.home_short,
      away_short: spec.away_short,
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: spec.lambda_home_pre,
      lambda_away_pre: spec.lambda_away_pre,
      current_minute: spec.current_minute,
      total_minutes: clock.total_minutes,
      added_time: clock.added_time,
      status: "paused",
      playback_speed: 1,
      telemetry_source: "custom_xg",
      auto_polling_seconds: null,
      feed_stale_seconds: null,
      feed_note_vi: null,
      feed_note_en: null,
      headline_vi: "",
      headline_en: "",
      live_stats: spec.live_stats,
      knockout: {
        enabled: false,
        is_two_leg: false,
        first_leg_home_goals: 0,
        first_leg_away_goals: 0,
        home_penalty_skill: 0.5,
      },
      radar: { upset_score: 0, late_goal_tension_10m: 0, tactical_surge_mult: 1, tactical_surge_team: "", tags: [] },
      var_rollback_depth: 0,
      var_rollback_count: 0,
      last_var_notice_vi: "",
      last_var_notice_en: "",
      prior: null,
      kickoff: null,
      called_off: null,
    },
    allEvents: spec.events.map((e) => ({ detail_vi: "", detail_en: "", ...e })),
    shots: [],
    manualStateOverride: spec.manual_state_override,
    manualStatsOverride: spec.live_stats,
    minuteTelemetry: {},
    statsHistory: [],
    roster: [],
    substitutions: [],
    shootoutTakers: {},
    rateMult: { home: 1, away: 1 },
    shootout: false,
  };
}

describe("offline engine parity with the Python engine", () => {
  it("has fixtures for every section", () => {
    for (const section of ["query", "shot_xg", "strength", "knockout", "chain", "match"] as const) {
      expect(fixtures[section].length).toBeGreaterThan(0);
    }
  });

  it.each(fixtures.query.map((c, i) => [i, c] as const))("tr.query case %i", (_i, c) => {
    const { engine, minute, state, added_time } = c.input;
    expectParity(trQuery(engineInputs(engine), minute, state, added_time), c.output);
  });

  it.each(fixtures.what_if_parse.map((c) => [c.input.question, `${c.input.state.home_goals}-${c.input.state.away_goals}`, c] as const))(
    "What-If question %j at %s",
    (_q, _s, c) => {
      const { question, minute, state, total_minutes, added_time, home_team, away_team, home_short, away_short } = c.input;
      const teams = { homeTeam: home_team, awayTeam: away_team, homeShort: home_short, awayShort: away_short };
      const parse = () => parseWhatIfIntent({ question, lang: "vi" }, minute, state, teams, total_minutes, added_time);
      if (c.not_understood === null) {
        expectParity(parse(), c.scenario);
        return;
      }
      try {
        parse();
        expect.unreachable("the backend does not understand this question");
      } catch (err) {
        if (!(err instanceof WhatIfNotUnderstood)) throw err;
        expect([err.messageVi, err.messageEn]).toEqual(c.not_understood);
      }
    }
  );

  it.each(fixtures.shot_xg.map((c, i) => [i, c] as const))("shot xG case %i", (_i, c) => {
    const { x, y, team, is_header, is_set_piece, is_penalty, under_pressure } = c.input;
    expectParity(
      shotGeometryXg(x, y, team, {
        isHeader: is_header,
        isSetPiece: is_set_piece,
        isPenalty: is_penalty,
        underPressure: under_pressure,
      }),
      c.output
    );
  });

  it.each(fixtures.strength.map((c, i) => [i, c] as const))("season-stats strength case %i", (_i, c) => {
    expectParity(convertSeasonStats(c.input.home, c.input.away), c.output);
  });

  it.each(fixtures.knockout.map((c, i) => [i, c] as const))("knockout case %i", (_i, c) => {
    const { engine, minute, state, added_time, knockout } = c.input;
    const q = trQuery(engineInputs(engine), minute, state, added_time);
    expectParity(
      knockoutQualification(q, engine.lambda_home_pre, engine.lambda_away_pre, knockout, engine.total_minutes),
      c.output
    );
  });

  it.each(fixtures.chain.map((c, i) => [i, c] as const))("chained What-If case %i", (_i, c) => {
    const { engine, current_minute, state, added_time, home_team, away_team, steps } = c.input;
    const res = runChainedWhatIf(
      {
        engine: engineInputs(engine),
        currentMinute: current_minute,
        state,
        homeTeam: home_team,
        awayTeam: away_team,
        addedTime: added_time,
      },
      steps,
      "en"
    );
    expectParity(res, c.output);
  });

  it.each(fixtures.match.map((c, i) => [c.input.match_id, c] as const))("match %s", (_id, c) => {
    const expected = c.output as {
      clock: MatchClockJson;
      scrubs: { params: TrajectoryQueryParams; output: unknown }[];
    } & Record<string, unknown>;
    const seed = seedFromSpec(c.input, expected.clock);
    const full = buildFullState(seed);
    expectParity(
      {
        events: full.events,
        markers: full.markers,
        ribbon: full.ribbon,
        current_query: full.current_query,
        state: full.match.state,
        radar: full.match.radar,
        clock: { total_minutes: full.match.total_minutes, added_time: full.match.added_time },
        scrubs: expected.scrubs.map((s) => ({ params: s.params, output: queryAtMinute(seed, s.params) })),
      },
      expected
    );
  });
});

describe("whole matches on the device match the backend's", () => {
  it("has seeds, snapshots and line-up cases", () => {
    expect(replay.seeds.length).toBeGreaterThanOrEqual(10);
    expect(replay.snapshots.length).toBeGreaterThan(replay.seeds.length);
    expect(replay.roster_csv.length).toBeGreaterThan(0);
  });

  const seedAt = (id: string, minute: number): OfflineMatchSeed => {
    const sent = replay.seeds.find((s) => s.summary.match_id === id);
    if (!sent) throw new Error(`no seed ${id}`);
    const seed = seedFromApi(sent);
    return { ...seed, summary: { ...seed.summary, current_minute: minute } };
  };

  it.each(replay.snapshots.map((c) => [`${c.match_id} at ${c.minute}'`, c] as const))("%s", (_name, c) => {
    const seed = seedAt(c.match_id, c.minute);
    const snap = new MatchSnapshot(seed);
    expectParity(
      {
        full_state: snap.fullState(),
        analytics: snap.analytics(),
        coach_home: snap.coachLab("home"),
        coach_away: snap.coachLab("away"),
        desk: snap.broadcastDesk(),
        scrubs: c.output.scrubs.map((s) => ({ params: s.params, output: queryAtMinute(seed, s.params) })),
        swaps: c.output.swaps.map((s) => ({
          params: s.params,
          output: snap.simulateSwap(s.params.side, s.params.player_out_id, s.params.player_in_id),
        })),
      },
      c.output
    );
  });

  it.each(replay.roster_csv.map((c, i) => [i, c] as const))("line-up CSV case %i", (_i, c) => {
    expectParity(parseRosterCsv(c.input.csv, c.input.home_team, c.input.away_team), c.output);
  });
});

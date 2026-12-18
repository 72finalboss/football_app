// Offline mirror of backend app/engine/match_timeline.py: one match's goals, red cards, shots and per-minute counts on
// one match clock, and the live statistics known at any minute (what the in-play model is fitted on and served).
import type { LiveTacticalStats, MatchEvent, MatchStateSnapshot, ShotEvent, TeamSide } from "@/types/match";
import { pySum } from "./pyformat";

const SHOT_WINDOW_MIN = 10;
const XG_FAST_DECAY_MIN = 5;
const XG_SLOW_DECAY_MIN = 15;
const BOX_WINDOW_MIN = 15;
const TILT_WINDOW_MIN = 15;
const BOX_X_PCT = (102 * 100) / 120;
const BOX_Y_PCT: [number, number] = [(18 * 100) / 80, (62 * 100) / 80];

export const COUNT_KEYS = ["h_passes", "a_passes", "h_f3", "a_f3", "h_cor", "a_cor"] as const;
/** Passes, final-third entries and corners of one whole minute k (the clock interval (k-1, k]). */
export type MinuteCounts = Record<(typeof COUNT_KEYS)[number], number>;

/** A feed's running statistics at one poll (backend ManagedMatch.stats_history). */
export interface StatsHistoryPoint {
  minute: number;
  stats: LiveTacticalStats;
}

/** Where an event stored as (minute, added_minute) sits on the match clock. */
export function effectiveMinute(minute: number, addedMinute: number, regulationMinutes: number): number {
  return minute < regulationMinutes ? minute : minute + addedMinute;
}

/** The events with stoppage before the final period folded into its period's end (minute + added_minute is then
 * each event's effective minute). */
export function onClock(events: readonly MatchEvent[], regulationMinutes: number): MatchEvent[] {
  return events.map((ev) => (ev.minute < regulationMinutes && ev.added_minute > 0 ? { ...ev, added_minute: 0 } : ev));
}

function fieldTiltShare(homeEntries: number, awayEntries: number): number {
  const tot = homeEntries + awayEntries;
  return tot > 0 ? homeEntries / tot : 0.5;
}

interface TimelineShot {
  minute: number;
  team: TeamSide;
  xg: number;
  inBox: boolean;
  onTarget: boolean;
}

function inBox(team: TeamSide, x: number, y: number): boolean {
  const inX = team === "home" ? x >= BOX_X_PCT : x <= 100 - BOX_X_PCT;
  return inX && BOX_Y_PCT[0] <= y && y <= BOX_Y_PCT[1];
}

/** backend MatchTimeline.from_feed / state_at / live_stats_at. */
export class MatchTimeline {
  private readonly goals: [number, TeamSide][];
  private readonly reds: [number, TeamSide][];
  private readonly shots: TimelineShot[];
  private readonly counts: Map<number, MinuteCounts>;

  constructor(
    events: readonly MatchEvent[],
    shots: readonly ShotEvent[] = [],
    minuteCounts: Readonly<Record<string, Partial<MinuteCounts>>> | null = null,
    regulationMinutes = 90
  ) {
    const goals: [number, TeamSide][] = [];
    const reds: [number, TeamSide][] = [];
    for (const ev of events) {
      const t = effectiveMinute(ev.minute, ev.added_minute, regulationMinutes);
      if (ev.type === "goal") goals.push([t, ev.team]);
      else if (ev.type === "red_card") reds.push([t, ev.team]);
    }
    this.goals = goals.sort((a, b) => a[0] - b[0]);
    this.reds = reds.sort((a, b) => a[0] - b[0]);
    this.shots = shots
      .map((s) => ({
        minute: s.minute,
        team: s.team,
        xg: s.xg,
        inBox: inBox(s.team, s.x, s.y),
        onTarget: s.outcome === "goal" || s.outcome === "saved",
      }))
      .sort((a, b) => a.minute - b.minute);
    this.counts = new Map();
    for (const [k, v] of Object.entries(minuteCounts ?? {})) {
      const c = {} as MinuteCounts;
      for (const key of COUNT_KEYS) c[key] = Math.trunc(v[key] ?? 0);
      this.counts.set(Math.trunc(Number(k)), c);
    }
  }

  /** Score and red cards at `minute` (events at exactly `minute` count unless `inclusive` is false). */
  stateAt(minute: number, inclusive = true): MatchStateSnapshot {
    const happened = (t: number) => (inclusive ? t <= minute + 1e-9 : t < minute - 1e-9);
    const count = (list: [number, TeamSide][], side: TeamSide) =>
      list.filter(([t, s]) => s === side && happened(t)).length;
    return {
      home_goals: count(this.goals, "home"),
      away_goals: count(this.goals, "away"),
      home_reds: count(this.reds, "home"),
      away_reds: count(this.reds, "away"),
    };
  }

  /** The live statistics at `minute`: shots at or before it, per-minute counts of the whole minutes up to it. */
  liveStatsAt(minute: number): LiveTacticalStats {
    const t = minute;
    const sh = this.shots.filter((s) => s.minute <= t + 1e-9);
    const side = (team: TeamSide) => {
      const mine = sh.filter((s) => s.team === team);
      const fast = pySum(mine.map((s) => s.xg * Math.exp(-(t - s.minute) / XG_FAST_DECAY_MIN)));
      const slow = pySum(mine.map((s) => s.xg * Math.exp(-(t - s.minute) / XG_SLOW_DECAY_MIN)));
      return {
        xg: pySum(mine.map((s) => s.xg)),
        shots: mine.length,
        sot: mine.filter((s) => s.onTarget).length,
        shots10: mine.filter((s) => t - s.minute < SHOT_WINDOW_MIN).length,
        fast,
        slow,
        box15: mine.filter((s) => t - s.minute <= BOX_WINDOW_MIN && s.inBox).length,
      };
    };
    const h = side("home");
    const a = side("away");

    const whole = Math.floor(t + 1e-9);
    const played: MinuteCounts[] = [];
    for (let k = 1; k <= whole; k++) {
      const c = this.counts.get(k);
      if (c) played.push(c);
    }
    const sum = (list: MinuteCounts[], key: keyof MinuteCounts) => list.reduce((acc, c) => acc + c[key], 0);
    const hP = sum(played, "h_passes");
    const aP = sum(played, "a_passes");
    const hPoss = hP + aP > 0 ? (hP / (hP + aP)) * 100 : 50;
    let tilt: number | null = null;
    if (this.counts.size > 0) {
      const recent: MinuteCounts[] = [];
      for (let k = Math.max(1, whole - (TILT_WINDOW_MIN - 1)); k <= whole; k++) {
        const c = this.counts.get(k);
        if (c) recent.push(c);
      }
      tilt = fieldTiltShare(sum(recent, "h_f3"), sum(recent, "a_f3"));
    }
    return {
      home_xg: h.xg,
      away_xg: a.xg,
      home_shots: h.shots,
      away_shots: a.shots,
      home_sot: h.sot,
      away_sot: a.sot,
      home_shots_10m: h.shots10,
      away_shots_10m: a.shots10,
      home_xg_5m_decay: h.fast,
      away_xg_5m_decay: a.fast,
      home_xg_15m_decay: h.slow,
      away_xg_15m_decay: a.slow,
      home_box_shots_15m: h.box15,
      away_box_shots_15m: a.box15,
      home_possession: hPoss,
      away_possession: 100 - hPoss,
      home_corners: sum(played, "h_cor"),
      away_corners: sum(played, "a_cor"),
      home_field_tilt_15m: tilt,
    };
  }
}

/** The feed statistics of the last poll at or before `minute` (backend ManagedMatch.live_stats_at), null before
 * the first. */
export function statsHistoryAt(history: readonly StatsHistoryPoint[], minute: number): LiveTacticalStats | null {
  let found: LiveTacticalStats | null = null;
  for (const p of history) {
    if (p.minute <= minute + 1e-9) found = p.stats;
    else break;
  }
  return found;
}

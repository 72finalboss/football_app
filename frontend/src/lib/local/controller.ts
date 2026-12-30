// Plays and changes this device's matches: the playback clock and every change a viewer can make (goals, red cards,
// shots, VAR undo, statistics, knockout set-up, line-ups, substitutions). These were the server's LiveMatchManager
// changes; they now run here, on this device's own copy of a match, and are kept on the device only.
import type {
  BroadcastCasterDeskResponse,
  CoachDecisionLabResponse,
  EventType,
  KnockoutConfig,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchEvent,
  MatchFullStateResponse,
  MatchStateSnapshot,
  MatchSummary,
  PlayerSwapRecommendation,
  RosterUpdateRequest,
  ShotEvent,
  ShotLogCreateRequest,
  SwapSimulateRequest,
  TeamSide,
  TrajectoryQueryResult,
} from "@/types/match";
import { formatMinuteLabel, shotGeometryXg } from "@/lib/offline/engine";
import {
  MatchSnapshot,
  activeEvents,
  activeShots,
  currentLiveStats,
  overridesApply,
  queryAtMinute,
  statsEditsOf,
  type OfflineMatchSeed,
  type StatsEdit,
  type TrajectoryQueryParams,
} from "@/lib/offline/match";
import { pyFixed, pyRound } from "@/lib/offline/pyformat";
import { parseRosterCsv } from "@/lib/offline/roster";
import { statsHistoryAt } from "@/lib/offline/timeline";
import { xgKnown } from "@/lib/xg";
import { shortId, withProfileDefaults } from "./seeds";
import { browserStorage, createLocalStore, type LocalStore } from "./store";
import { VAR_CHECKPOINTS_KEPT, type LocalMatch } from "./types";

export type PlaybackAction = "play" | "pause" | "reset" | "seek" | "speed";
type Listener = (fs: MatchFullStateResponse) => void;

/** The clock the ticker runs on (tests pass fake timers). */
export interface Clock {
  setInterval(fn: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
  now(): number;
}

const realClock: Clock = {
  setInterval: (fn, ms) => setInterval(fn, ms),
  clearInterval: (h) => clearInterval(h as ReturnType<typeof setInterval>),
  now: () => Date.now(),
};

/** The ticker's period and minutes per tick at 1x (as the server's replay clock ran before playback moved here). */
export const TICK_MS = 1000;
const MINUTES_PER_TICK = 0.4;
/** While a match plays, its minute is saved at most this often (and whenever it stops or is closed). */
const SAVE_WHILE_PLAYING_MS = 5000;

interface Entry {
  match: LocalMatch;
  snapshot: MatchSnapshot | null;
  full: MatchFullStateResponse | null;
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** What a match played on this device shows: nothing about it is polled from a feed. */
function onDevice(summary: MatchSummary): MatchSummary {
  return { ...summary, auto_polling_seconds: null, feed_stale_seconds: null };
}

/** `state` with `ev` in it: a score given by a feed may be ahead of the events it listed, so it is kept and added to. */
function withEvent(state: MatchStateSnapshot | null, ev: MatchEvent): MatchStateSnapshot | null {
  if (!state || (ev.type !== "goal" && ev.type !== "red_card")) return state;
  const key = ev.type === "goal" ? (ev.team === "home" ? "home_goals" : "away_goals") : ev.team === "home" ? "home_reds" : "away_reds";
  return { ...state, [key]: state[key] + 1 };
}

/** An event's minute and stoppage minute for a moment `minute` of a match of `total` minutes (the backend's). */
function eventClock(minute: number, total: number): Pick<MatchEvent, "minute" | "added_minute"> {
  return {
    minute: pyRound(Math.min(total, minute), 1),
    added_minute: minute > total ? Math.max(0, pyRound(minute - total, 0)) : 0,
  };
}

/** Move the match to `minute`: sent back, its overrides wait until the minute they describe comes again. */
function moveTo(m: LocalMatch, minute: number): void {
  const s = m.seed.summary;
  if (minute < s.current_minute) for (const v of [m.seed, ...m.varCheckpoints]) v.overrideFrom ??= s.current_minute;
  s.current_minute = minute;
}

/** A goal or red card now: the match goes on from here, so nothing later comes and the overrides describe it now. */
function goOnFromHere(seed: OfflineMatchSeed): void {
  const now = seed.summary.current_minute;
  seed.allEvents = activeEvents(seed);
  seed.shots = activeShots(seed);
  seed.statsEdits = statsEditsOf(seed).filter((e) => e.from <= now + 1e-9);
  seed.statsHistory = seed.statsHistory.filter((p) => p.minute <= now + 1e-9);
  if (!overridesApply(seed)) {
    seed.manualStatsOverride = statsHistoryAt(seed.statsHistory, now);
    seed.manualStateOverride = null;
  }
  delete seed.overrideFrom;
}

/** Statistics given by a feed with one more shot in them (its xG only when the feed counts xG). */
function withShot(stats: LiveTacticalStats, shot: ShotEvent, countsXg: boolean): LiveTacticalStats {
  const out = { ...stats };
  const xg = countsXg ? shot.xg : 0;
  const onTarget = shot.outcome === "goal" || shot.outcome === "saved" ? 1 : 0;
  if (shot.team === "home") {
    out.home_shots += 1;
    out.home_sot += onTarget;
    out.home_xg = pyRound(out.home_xg + xg, 4);
  } else {
    out.away_shots += 1;
    out.away_sot += onTarget;
    out.away_xg = pyRound(out.away_xg + xg, 4);
  }
  return out;
}

/** A feed's figures do not know a shot logged now: it is added to them from now on (without any, shots are counted). */
function addToFeed(seed: OfflineMatchSeed, shot: ShotEvent, score: MatchStateSnapshot): void {
  const now = seed.summary.current_minute;
  const plus = (stats: LiveTacticalStats) => withShot(stats, shot, xgKnown(stats, score));
  const given = overridesApply(seed) ? seed.manualStatsOverride : statsHistoryAt(seed.statsHistory, now);
  const past = seed.statsHistory.filter((p) => p.minute <= now + 1e-9).length;
  if (past && given) seed.statsHistory.splice(past, 0, { minute: now, stats: given });
  seed.statsHistory = seed.statsHistory.map((p, i) => (i < past ? p : { ...p, stats: plus(p.stats) }));
  if (seed.manualStatsOverride) seed.manualStatsOverride = plus(seed.manualStatsOverride);
  if (overridesApply(seed)) delete seed.overrideFrom; // they count this shot, so they describe the match from now on
}

export class LocalMatches {
  private readonly entries = new Map<string, Entry>();
  private readonly listeners = new Map<string, Set<Listener>>();
  /** ids whose minute moved since they were last saved */
  private readonly dirty = new Set<string>();
  private readonly savedAt = new Map<string, number>();
  private ticker: unknown = null;
  /** ids whose latest version could not be saved (storage full): they live in memory until the app closes */
  readonly unsaved = new Set<string>();

  constructor(
    private readonly store: LocalStore,
    private readonly clock: Clock = realClock
  ) {}

  // ---- the matches

  get(id: string): LocalMatch | null {
    return this.entry(id)?.match ?? null;
  }

  /** every match on this device, changed most recently first */
  list(): LocalMatch[] {
    const byId = new Map(this.store.list().map((m) => [m.id, m]));
    for (const [id, e] of this.entries) byId.set(id, e.match);
    return [...byId.values()].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  }

  add(match: LocalMatch): void {
    this.entries.set(match.id, { match, snapshot: null, full: null });
    this.persist(match);
    this.notify(match.id);
    this.syncTicker();
  }

  remove(id: string): void {
    this.entries.delete(id);
    this.dirty.delete(id);
    this.unsaved.delete(id);
    this.store.remove(id);
  }

  private entry(id: string): Entry | null {
    let e = this.entries.get(id);
    if (!e) {
      const match = this.store.load(id);
      if (!match) return null;
      e = { match, snapshot: null, full: null };
      this.entries.set(id, e);
    }
    return e;
  }

  // ---- what a match shows (computed once per version)

  private snapshotOf(e: Entry): MatchSnapshot {
    e.snapshot ??= new MatchSnapshot(e.match.seed);
    return e.snapshot;
  }

  fullState(id: string): MatchFullStateResponse | null {
    const e = this.entry(id);
    if (!e) return null;
    if (!e.full) {
      const fs = this.snapshotOf(e).fullState();
      e.full = { ...fs, match: onDevice(fs.match) };
    }
    return e.full;
  }

  /** the summary only (the home screen's card): no ribbon */
  summary(id: string): MatchSummary | null {
    const e = this.entry(id);
    return e ? onDevice(this.snapshotOf(e).summary()) : null;
  }

  query(id: string, params: TrajectoryQueryParams): TrajectoryQueryResult | null {
    const e = this.entry(id);
    if (!e) return null;
    const { seed } = e.match;
    // a minute still to come (the slider dragged forward) is shown with the goals the match has by then
    const ahead = params.minute > seed.summary.current_minute;
    return queryAtMinute(ahead ? { ...seed, summary: { ...seed.summary, current_minute: params.minute } } : seed, params);
  }

  analytics(id: string): MatchAnalyticsResponse | null {
    const e = this.entry(id);
    return e ? this.snapshotOf(e).analytics() : null;
  }

  coachLab(id: string, side: TeamSide): CoachDecisionLabResponse | null {
    const e = this.entry(id);
    return e ? this.snapshotOf(e).coachLab(side) : null;
  }

  broadcastDesk(id: string): BroadcastCasterDeskResponse | null {
    const e = this.entry(id);
    return e ? this.snapshotOf(e).broadcastDesk() : null;
  }

  // ---- following a match

  /** `listener` gets the match's full state at every change and tick; the returned function stops it. */
  subscribe(id: string, listener: Listener): () => void {
    let set = this.listeners.get(id);
    if (!set) {
      set = new Set();
      this.listeners.set(id, set);
    }
    set.add(listener);
    this.syncTicker();
    return () => {
      set.delete(listener);
      if (set.size === 0) {
        this.listeners.delete(id);
        this.flush(id);
      }
      this.syncTicker();
    };
  }

  /** Save the minute of every match that moved since it was last saved (the app going to the background, closing). */
  flush(id?: string): void {
    for (const d of id === undefined ? [...this.dirty] : [id]) {
      const e = this.entries.get(d);
      if (e && this.dirty.has(d)) this.persist(e.match);
    }
  }

  private notify(id: string): void {
    const set = this.listeners.get(id);
    if (!set?.size) return;
    const fs = this.fullState(id);
    if (fs) for (const fn of [...set]) fn(fs);
  }

  private persist(match: LocalMatch): void {
    if (this.store.save(match)) this.unsaved.delete(match.id);
    else this.unsaved.add(match.id);
    this.dirty.delete(match.id);
    this.savedAt.set(match.id, this.clock.now());
  }

  private replace(e: Entry, match: LocalMatch): void {
    e.match = match;
    e.snapshot = null;
    e.full = null;
  }

  // ---- the playback clock (the server ran it for everyone before; now each device runs it for its own open matches)

  private playing(): string[] {
    return [...this.listeners.keys()].filter((id) => this.entries.get(id)?.match.seed.summary.status === "live");
  }

  private syncTicker(): void {
    const needed = this.playing().length > 0;
    if (needed && this.ticker === null) {
      this.ticker = this.clock.setInterval(() => this.tick(), TICK_MS);
    } else if (!needed && this.ticker !== null) {
      this.clock.clearInterval(this.ticker);
      this.ticker = null;
    }
  }

  /** Advance every open match that is playing by 0.4 minutes x its speed; at the end of play it stops at full time. */
  tick(): void {
    const now = this.clock.now();
    for (const id of this.playing()) {
      const e = this.entries.get(id);
      if (!e) continue;
      const s = e.match.seed.summary;
      const fullEnd = s.total_minutes + s.added_time;
      const next = s.current_minute + MINUTES_PER_TICK * s.playback_speed;
      const summary: typeof s =
        next >= fullEnd ? { ...s, current_minute: fullEnd, status: "ft" } : { ...s, current_minute: pyRound(next, 2) };
      this.replace(e, {
        ...e.match,
        seed: { ...e.match.seed, summary },
        updatedAt: new Date(now).toISOString(),
      });
      this.dirty.add(id);
      if (summary.status === "ft" || now - (this.savedAt.get(id) ?? 0) >= SAVE_WHILE_PLAYING_MS) this.persist(e.match);
      this.notify(id);
    }
    this.syncTicker();
  }

  // ---- changes (each one on a copy of the match: a state already shown never changes under the viewer)

  /** Apply `fn` to a copy of the match; `fn` returns false when there is nothing to change. */
  private change(id: string, fn: (m: LocalMatch) => boolean | void): MatchFullStateResponse | null {
    const e = this.entry(id);
    if (!e) return null;
    const draft = clone(e.match);
    if (fn(draft) === false) return null;
    draft.seed.summary.var_rollback_depth = draft.varCheckpoints.length;
    draft.updatedAt = new Date(this.clock.now()).toISOString();
    this.replace(e, draft);
    this.persist(draft);
    this.notify(id);
    this.syncTicker();
    return this.fullState(id);
  }

  /** backend LiveMatchManager.control_match; Reset goes back to the match as it was made or copied. */
  control(id: string, action: PlaybackAction, opts: { minute?: number; speed?: number } = {}): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      const s = m.seed.summary;
      const fullEnd = s.total_minutes + s.added_time;
      switch (action) {
        case "play":
          if (s.current_minute >= fullEnd) {
            moveTo(m, 0); // played again from kick-off
          }
          s.status = "live";
          if (opts.speed != null) s.playback_speed = opts.speed;
          return;
        case "pause":
          s.status = "paused";
          return;
        case "reset": {
          const speed = s.playback_speed;
          m.seed = clone(m.original);
          m.varCheckpoints = [];
          const r = m.seed.summary;
          if (opts.minute != null) r.current_minute = opts.minute;
          r.status = r.current_minute >= r.total_minutes + r.added_time && m.original.summary.status === "ft" ? "ft" : "paused";
          r.playback_speed = speed;
          return;
        }
        case "seek":
          if (opts.minute == null) return false;
          moveTo(m, Math.max(0, Math.min(fullEnd, opts.minute)));
          if (s.current_minute >= fullEnd) s.status = "ft";
          else if (s.status === "ft") s.status = "paused";
          return;
        case "speed":
          if (opts.speed == null) return false;
          s.playback_speed = opts.speed;
          return;
      }
    });
  }

  /**
   * backend ManagedMatch.push_var_snapshot: what VAR undo restores, taken before a change at its minute. `cuts`: the
   * change drops what came later (goOnFromHere).
   */
  private checkpoint(m: LocalMatch, cuts: boolean, labelVi: string, labelEn: string): void {
    const now = m.seed.summary.current_minute;
    const laterStats = m.seed.statsHistory.filter((p) => p.minute > now + 1e-9);
    m.varCheckpoints.push({
      labelVi,
      labelEn,
      events: clone(m.seed.allEvents),
      shots: clone(m.seed.shots),
      manualStateOverride: clone(m.seed.manualStateOverride),
      manualStatsOverride: clone(m.seed.manualStatsOverride),
      overrideFrom: m.seed.overrideFrom,
      statsEdits: statsEditsOf(m.seed).filter((e) => cuts && e.from > now + 1e-9),
      laterStats,
      statsKept: m.seed.statsHistory.length - laterStats.length,
    });
    if (m.varCheckpoints.length > VAR_CHECKPOINTS_KEPT) m.varCheckpoints = m.varCheckpoints.slice(-VAR_CHECKPOINTS_KEPT);
  }

  /**
   * backend LiveMatchManager.add_live_event: a goal or red card at `minute` (now when unset). The match goes on from
   * there: what came after that minute is dropped.
   */
  addEvent(
    id: string,
    req: { minute?: number | null; type: EventType; team: TeamSide; player?: string }
  ): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      const s = m.seed.summary;
      const evMin = req.minute ?? s.current_minute;
      const label = req.team === "home" ? s.home_short : s.away_short;
      const player = req.player?.trim() || (req.team === "home" ? s.home_team : s.away_team);
      const goal = req.type === "goal";
      const at = formatMinuteLabel(evMin, s.total_minutes);
      const on = eventClock(evMin, s.total_minutes);
      s.current_minute = Math.max(s.current_minute, evMin, on.minute + on.added_minute);
      this.checkpoint(m, true, `${goal ? "Bàn thắng" : "Thẻ đỏ"} ${label} (${at})`, `${goal ? "Goal" : "Red card"} ${label} (${at})`);
      goOnFromHere(m.seed);
      const ev: MatchEvent = {
        id: `ev-${shortId()}`,
        ...on,
        type: req.type,
        team: req.team,
        player,
        detail_vi: "",
        detail_en: "",
      };
      // a logged goal has no shot location: no shot / xG is invented for it (use the shot logger for that)
      m.seed.allEvents.push(ev);
      m.seed.manualStateOverride = withEvent(m.seed.manualStateOverride, ev);
    });
  }

  /**
   * backend LiveMatchManager.add_pitch_shot: a shot tapped on the pitch, its xG from the fitted shot model. After a
   * goal the match goes on from there, as in addEvent; any other shot is one more, and nothing is dropped.
   */
  addShot(id: string, req: ShotLogCreateRequest): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      const s = m.seed.summary;
      const shMin = req.minute ?? s.current_minute;
      const label = req.team === "home" ? s.home_short : s.away_short;
      const player = req.player?.trim() || (req.team === "home" ? s.home_team : s.away_team);
      const goal = req.outcome === "goal";
      const at = formatMinuteLabel(shMin, s.total_minutes);
      const on = eventClock(shMin, s.total_minutes);
      s.current_minute = Math.max(s.current_minute, shMin, on.minute + on.added_minute);
      this.checkpoint(m, goal, `${goal ? "Bàn thắng (Sút)" : "Cú sút"} ${label} (${at})`, `${goal ? "Goal (Shot)" : "Shot"} ${label} (${at})`);
      if (goal) goOnFromHere(m.seed);
      const flags = {
        isHeader: req.is_header ?? false,
        isSetPiece: req.is_set_piece ?? false,
        isPenalty: req.is_penalty ?? false,
        underPressure: req.under_pressure ?? false,
      };
      const geo = shotGeometryXg(req.x, req.y, req.team, flags);
      const shId = `sh-${shortId()}`;
      const shot: ShotEvent = {
        id: shId,
        minute: goal ? on.minute + on.added_minute : pyRound(shMin, 2), // a goal and its shot share one minute
        team: req.team,
        player,
        x: pyRound(req.x, 2),
        y: pyRound(req.y, 2),
        xg: geo.xg,
        outcome: req.outcome ?? "saved",
        body_part: flags.isHeader ? "head" : "right_foot",
        distance_m: geo.distance_m,
        goal_angle_deg: geo.goal_angle_deg,
        is_header: flags.isHeader,
        is_set_piece: flags.isSetPiece,
        is_penalty: flags.isPenalty,
        under_pressure: flags.underPressure,
        wpa_swing: 0,
        xg_source: "geometric_logistic",
      };
      m.seed.shots.push(shot);
      addToFeed(m.seed, shot, this.snapshotOf(this.entry(id)!).state);
      if (goal) {
        const detail = `xG ${pyFixed(geo.xg, 2)} (${pyFixed(geo.distance_m, 1)}m)`;
        const ev: MatchEvent = {
          id: `ev-${shId}`,
          ...on,
          type: "goal",
          team: req.team,
          player,
          detail_vi: detail,
          detail_en: detail,
        };
        m.seed.allEvents.push(ev);
        m.seed.manualStateOverride = withEvent(m.seed.manualStateOverride, ev);
      }
    });
  }

  /** backend LiveMatchManager.rollback_var_event: undo the latest goal, red card or shot. null when there is none. */
  varRollback(id: string, reason = "VAR Disallowed / Overturned"): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      const cp = m.varCheckpoints.pop();
      if (!cp) return false;
      m.seed.allEvents = cp.events;
      m.seed.shots = cp.shots;
      m.seed.manualStateOverride = cp.manualStateOverride;
      m.seed.manualStatsOverride = cp.manualStatsOverride;
      m.seed.overrideFrom = cp.overrideFrom;
      if (cp.laterStats) m.seed.statsHistory = [...m.seed.statsHistory.slice(0, cp.statsKept), ...cp.laterStats];
      // an older version's undo point holds every correction, not only the dropped ones: none is added twice
      const edits = statsEditsOf(m.seed);
      m.seed.statsEdits = [...edits, ...statsEditsOf(cp).filter((e) => edits.every((x) => x.from !== e.from))];
      const s = m.seed.summary;
      s.var_rollback_count += 1;
      s.last_var_notice_vi = `VAR hoàn tác: hủy ${cp.labelVi} — đã khôi phục chính xác tỉ số, bộ đếm xG & ma trận xác suất.`;
      s.last_var_notice_en = `VAR Rollback (${reason}): overturned ${cp.labelEn} — restored exact score, xG counter & matrix.`;
    });
  }

  /** The live statistics corrected by hand: what was changed is added to the running figures from now on. */
  updateStats(id: string, stats: LiveTacticalStats): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      const now = m.seed.summary.current_minute;
      const others = statsEditsOf(m.seed).filter((e) => e.from !== now); // one made at this very minute is replaced
      const running = currentLiveStats({ ...m.seed, statsEdits: others });
      const delta: StatsEdit["delta"] = {};
      for (const k of Object.keys(running) as (keyof LiveTacticalStats)[]) {
        const d = pyRound((stats[k] ?? 0) - (running[k] ?? 0), 4);
        if (running[k] !== null && stats[k] !== null && d !== 0) delta[k] = d;
      }
      const edits = Object.keys(delta).length ? [...others, { from: now, delta }] : others;
      m.seed.statsEdits = edits.length ? edits : undefined;
    });
  }

  /** backend LiveMatchManager.update_knockout_config */
  updateKnockout(id: string, knockout: KnockoutConfig): MatchFullStateResponse | null {
    return this.change(id, (m) => {
      m.seed.summary.knockout = clone(knockout);
    });
  }

  /**
   * backend LiveMatchManager.update_match_roster: a line-up as JSON or CSV; the home side's coach lab after it, null
   * when no player could be read from it (the line-up stays as it was).
   */
  updateRoster(id: string, req: RosterUpdateRequest): CoachDecisionLabResponse | null {
    const done = this.change(id, (m) => {
      if (req.roster?.length) {
        m.seed.roster = req.roster.map(withProfileDefaults);
      } else if (req.csv_text) {
        const parsed = parseRosterCsv(req.csv_text, m.seed.summary.home_team, m.seed.summary.away_team);
        if (!parsed.length) return false;
        m.seed.roster = parsed;
      }
    });
    return done ? this.coachLab(id, "home") : null;
  }

  /**
   * backend LiveMatchManager.simulate_swap: a substitution's effect on the match now; `apply_to_match` makes it (the
   * substitution is recorded and both sides' scoring rates take its multipliers).
   */
  simulateSwap(id: string, req: SwapSimulateRequest): PlayerSwapRecommendation | null {
    const e = this.entry(id);
    if (!e) return null;
    const side = req.side ?? "home";
    const snap = this.snapshotOf(e);
    const rec = snap.simulateSwap(side, req.player_out_id, req.player_in_id);
    if (!rec || !req.apply_to_match) return rec;
    const rosterNow = snap.roster;
    this.change(id, (m) => {
      if (!m.seed.roster.length) m.seed.roster = clone(rosterNow);
      m.seed.substitutions.push({
        minute: pyRound(m.seed.summary.current_minute, 1),
        team: side,
        player_out: rec.starter_out.name,
        player_in: rec.sub_in.name,
      });
      const mult = m.seed.rateMult;
      if (side === "home") {
        mult.home = pyRound(mult.home * rec.attack_mult, 4);
        mult.away = pyRound(mult.away * rec.defense_mult, 4);
      } else {
        mult.away = pyRound(mult.away * rec.attack_mult, 4);
        mult.home = pyRound(mult.home * rec.defense_mult, 4);
      }
    });
    return rec;
  }
}

/** This device's matches (the app's one instance), saved in the browser's / app's localStorage. */
export const localMatches = new LocalMatches(createLocalStore(browserStorage()));

if (typeof window !== "undefined") {
  // a playing match's minute is saved every few seconds: save it now when the app may be closed or suspended
  window.addEventListener("pagehide", () => localMatches.flush());
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") localMatches.flush();
  });
}

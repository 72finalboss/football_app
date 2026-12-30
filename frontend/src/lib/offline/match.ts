// Offline mirror of a backend ManagedMatch and its EvaluatedSnapshot (backend/app/services/managed_match.py):
// the match clock as known at each minute, live statistics from the timeline or the feed's history, state, ribbon and
// markers (backend/app/engine/momentum.py), the scrubber query (GET /matches/{id}/query), analytics, Coach Lab and the
// broadcast desk. Everything a viewer sees of a match can be computed here from its seed, with no server.
import type {
  BroadcastCasterDeskResponse,
  CoachDecisionLabResponse,
  EventTimelineMarker,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchEvent,
  MatchFullStateResponse,
  MatchSeed,
  MatchStateSnapshot,
  MatchSummary,
  PlayerProfile,
  PlayerSwapRecommendation,
  RibbonPoint,
  ShotEvent,
  TeamSide,
  TrajectoryQueryResult,
} from "@/types/match";
import { coachLab, goalThreat, simulateSwap, zonesAndFinishing } from "./coach";
import { eventMinuteLabel, expectedStoppage, formatMinuteLabel, knockoutQualification, trQuery, type EngineInputs } from "./engine";
import { bayesianSummary, casterDesk, computeRadar, momentumWave, wpaLeaderboard } from "./panels";
import { pyFixed, pyRound } from "./pyformat";
import { activeRosterAt, type Substitution } from "./roster";
import type { ShootoutTakers } from "./shootout";
import { MatchTimeline, effectiveMinute, onClock, statsHistoryAt, type MinuteCounts, type StatsHistoryPoint } from "./timeline";

/** The summary fields a seed carries: everything but what is computed at the current minute. */
export type SeedSummary = Omit<MatchSummary, "state" | "probabilities" | "most_likely_score" | "projected_final_goals">;

/** Statistics corrected by hand: `delta` is added to the running figures from minute `from` on. */
export interface StatsEdit {
  from: number;
  delta: Partial<Record<keyof LiveTacticalStats, number>>;
}

/**
 * The fields of a backend ManagedMatch that decide what it shows. `summary.total_minutes` / `added_time` are the
 * match's own figures, as ManagedMatch keeps them (a replay's real length and stoppage, a feed's latest); what is
 * known at a minute is computed from them (`clockAt`). The summary's `live_stats` and `radar` are ignored (computed).
 */
export interface OfflineMatchSeed {
  summary: SeedSummary;
  allEvents: MatchEvent[];
  shots: ShotEvent[];
  /** Score / red cards entered by hand or given by a feed: the state now (backend manual_state_override). */
  manualStateOverride: MatchStateSnapshot | null;
  /** Live statistics entered by hand or given by a feed: the statistics now (backend manual_stats_override). */
  manualStatsOverride: LiveTacticalStats | null;
  /**
   * The minute the two overrides describe, kept when the match is sent back before it: until that minute is reached
   * again the match is its events and earlier statistics. Missing: they describe the match now.
   */
  overrideFrom?: number;
  /** The corrections made by hand (one, not a list, in matches saved by an older version): read with `statsEditsOf`. */
  statsEdits?: StatsEdit | StatsEdit[];
  /** Per-minute passes, final-third entries and corners (backend minute_telemetry). */
  minuteTelemetry: Record<string, MinuteCounts>;
  /** A feed's statistics at each poll, in clock order (backend stats_history). */
  statsHistory: StatsHistoryPoint[];
  /** The line-up as the source gave it (backend base_roster); empty when it gave none. */
  roster: PlayerProfile[];
  substitutions: Substitution[];
  shootoutTakers: ShootoutTakers;
  /** The side that won the shoot-out (backend shootout_winner); missing in matches saved by an older version. */
  shootoutWinner?: TeamSide | null;
  /** Scoring-rate multipliers from applied substitutions (backend manual_rate_mult_home / _away). */
  rateMult: { home: number; away: number };
  /** A feed match whose play is over with a shoot-out under way (backend ManagedMatch.shootout). */
  shootout: boolean;
}

/**
 * The engine's seed of a match the server sent (`GET /matches/{id}/seed`): its summary keeps everything but what is
 * computed at the current minute, with the match's own figures (pre-match rates, length, stoppage, minute) in place of
 * the summary's rounded / as-known-now ones.
 */
export function seedFromApi(s: MatchSeed): OfflineMatchSeed {
  const {
    state: _state,
    probabilities: _probabilities,
    most_likely_score: _mls,
    projected_final_goals: _pfg,
    ...summary
  } = s.summary;
  return {
    summary: {
      ...summary,
      lambda_home_pre: s.lambda_home_pre,
      lambda_away_pre: s.lambda_away_pre,
      current_minute: s.current_minute,
      total_minutes: s.total_minutes,
      added_time: s.added_time,
    },
    allEvents: s.all_events,
    shots: s.shots,
    manualStateOverride: s.manual_state_override,
    manualStatsOverride: s.manual_stats_override,
    minuteTelemetry: s.minute_telemetry,
    statsHistory: s.stats_history,
    roster: s.roster,
    substitutions: s.substitutions,
    shootoutTakers: s.shootout_takers,
    shootoutWinner: s.shootout_winner,
    rateMult: { home: s.rate_mult_home, away: s.rate_mult_away },
    shootout: s.shootout,
  };
}

export interface TrajectoryQueryParams {
  minute: number;
  home_goals?: number;
  away_goals?: number;
  home_reds?: number;
  away_reds?: number;
  added_time?: number;
}

interface MatchEngine extends EngineInputs {
  /** On the match clock: minute + added_minute is each event's effective minute. */
  events: MatchEvent[];
}

const ZERO: MatchStateSnapshot = { home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 };

function definedOnly(state: Partial<MatchStateSnapshot>): Partial<MatchStateSnapshot> {
  return Object.fromEntries(Object.entries(state).filter(([, v]) => v !== undefined && v !== null));
}

/** backend ManagedMatch.active_events_monotonic: events up to the current minute, in match-clock order. */
export function activeEvents(seed: OfflineMatchSeed): MatchEvent[] {
  const s = seed.summary;
  const eff = (ev: MatchEvent) => effectiveMinute(ev.minute, ev.added_minute, s.total_minutes);
  return [...seed.allEvents]
    .sort((a, b) => eff(a) - eff(b) || a.added_minute - b.added_minute)
    .filter((ev) => eff(ev) <= s.current_minute + 1e-9);
}

/** backend ManagedMatch.active_shots. */
export function activeShots(seed: OfflineMatchSeed): ShotEvent[] {
  return [...seed.shots].sort((a, b) => a.minute - b.minute).filter((sh) => sh.minute <= seed.summary.current_minute + 1e-9);
}

function timelineOf(seed: OfflineMatchSeed): MatchTimeline {
  return new MatchTimeline(seed.allEvents, seed.shots, seed.minuteTelemetry, seed.summary.total_minutes);
}

/** Whether the match is at (or past) the minute its overrides describe. */
export function overridesApply(seed: OfflineMatchSeed): boolean {
  return seed.overrideFrom == null || seed.summary.current_minute >= seed.overrideFrom - 1e-9;
}

/** The hand corrections of a match or of an undo point. */
export function statsEditsOf(of: Pick<OfflineMatchSeed, "statsEdits">): StatsEdit[] {
  return [of.statsEdits ?? []].flat();
}

/** `stats` (at `minute`) with the hand corrections made by then. */
function withEdits<T extends LiveTacticalStats | null>(seed: OfflineMatchSeed, stats: T, minute: number): T {
  const deltas = statsEditsOf(seed).filter((e) => e.from <= minute + 1e-9).map((e) => e.delta);
  if (!stats || !deltas.length) return stats;
  const out: LiveTacticalStats = { ...stats };
  for (const [k, d] of deltas.flatMap((delta) => Object.entries(delta) as [keyof LiveTacticalStats, number][])) {
    const max = k.endsWith("possession") ? 100 : Infinity;
    out[k] = pyRound(Math.min(max, Math.max(0, (out[k] ?? 0) + d)), 4);
  }
  return out as T;
}

/** The statistics now without the hand corrections. */
function measuredLiveStats(seed: OfflineMatchSeed, timeline?: MatchTimeline): LiveTacticalStats {
  const now = seed.summary.current_minute;
  const given = overridesApply(seed) ? seed.manualStatsOverride : statsHistoryAt(seed.statsHistory, now);
  return given ?? (timeline ?? timelineOf(seed)).liveStatsAt(now);
}

/** backend ManagedMatch.current_live_stats. */
export function currentLiveStats(seed: OfflineMatchSeed, timeline?: MatchTimeline): LiveTacticalStats {
  return withEdits(seed, measuredLiveStats(seed, timeline), seed.summary.current_minute);
}

/** backend ManagedMatch.live_stats_at: the statistics known at `minute` (null: no live update there). */
export function liveStatsAt(seed: OfflineMatchSeed, minute: number, timeline?: MatchTimeline): LiveTacticalStats | null {
  if (minute >= seed.summary.current_minute - 1e-9) return currentLiveStats(seed, timeline);
  if (seed.statsHistory.length > 0) return withEdits(seed, statsHistoryAt(seed.statsHistory, minute), minute);
  if (seed.shots.length > 0 || Object.keys(seed.minuteTelemetry).length > 0) {
    return withEdits(seed, (timeline ?? timelineOf(seed)).liveStatsAt(minute), minute);
  }
  return null;
}

/**
 * backend ManagedMatch.clock_at: [match length, stoppage] as known at `minute`. A replay uses regulation (extra
 * time once the clock is past 90') and the expected stoppage until its final whistle; a feed match at its current
 * minute the feed's length and a stoppage of at least the feed's figure (its own figures once finished or in a
 * shoot-out); a custom match the user's figures.
 */
export function clockAt(seed: OfflineMatchSeed, minute: number): [number, number] {
  const s = seed.summary;
  if (s.mode === "custom") return [s.total_minutes, s.added_time];
  const known = Math.min(minute, s.current_minute);
  if (s.mode === "external" && minute >= s.current_minute - 1e-9) {
    if (s.status === "ft" || seed.shootout) return [s.total_minutes, s.added_time];
    return [s.total_minutes, expectedStoppage(known, s.total_minutes, s.added_time)];
  }
  const total = s.total_minutes > 90 && known > 90 ? s.total_minutes : 90;
  if (s.mode !== "external" && known >= s.total_minutes + s.added_time - 1e-9) return [total, s.added_time];
  return [total, expectedStoppage(known, total)];
}

/** backend ManagedMatch.build_engine with the given events (the active ones, in clock order) and statistics. */
function buildEngine(
  seed: OfflineMatchSeed,
  events: MatchEvent[],
  liveStats: LiveTacticalStats | null,
  clockMinute: number
): MatchEngine {
  const s = seed.summary;
  const [modelTotal] = clockAt(seed, clockMinute);
  // placed with the real length first, so re-placing them with the model's (never longer) keeps them there
  const placed = onClock(onClock(events, s.total_minutes), Math.max(1, Math.trunc(modelTotal)));
  return {
    lambdaHomePre: s.lambda_home_pre * seed.rateMult.home,
    lambdaAwayPre: s.lambda_away_pre * seed.rateMult.away,
    totalMinutes: modelTotal,
    liveStats,
    events: placed
      .map((ev, i) => ({ ev, i }))
      .sort((a, b) => a.ev.minute + a.ev.added_minute - (b.ev.minute + b.ev.added_minute) || a.i - b.i)
      .map(({ ev }) => ev),
  };
}

/** backend TrajectoryEngine.infer_state_at_minute. */
function inferState(events: readonly MatchEvent[], minute: number, inclusive = true): MatchStateSnapshot {
  const st = { ...ZERO };
  for (const ev of events) {
    const t = ev.minute + ev.added_minute;
    if (inclusive ? t > minute + 1e-9 : t >= minute - 1e-9) continue;
    if (ev.type === "goal") {
      if (ev.team === "home") st.home_goals += 1;
      else st.away_goals += 1;
    } else if (ev.type === "red_card") {
      if (ev.team === "home") st.home_reds += 1;
      else st.away_reds += 1;
    }
  }
  return st;
}

/** backend ManagedMatch.state_at: the logged events up to `minute`; a manual / feed state is the state now, so
 * from the current minute on it wins wherever it is ahead of the events (and is all there is without events). */
function stateAt(seed: OfflineMatchSeed, minute: number, eng: MatchEngine): MatchStateSnapshot {
  const ov = overridesApply(seed) ? seed.manualStateOverride : null;
  if (ov && seed.allEvents.length === 0) return ov;
  const inferred = inferState(eng.events, minute);
  if (!ov || minute < seed.summary.current_minute) return inferred;
  return {
    home_goals: Math.max(inferred.home_goals, ov.home_goals),
    away_goals: Math.max(inferred.away_goals, ov.away_goals),
    home_reds: Math.max(inferred.home_reds, ov.home_reds),
    away_reds: Math.max(inferred.away_reds, ov.away_reds),
  };
}

/** backend LiveMatchManager.query_match_minute (the ribbon scrubber): given fields replace the state at `minute`;
 * the match length, stoppage and live statistics are those known at `minute`. */
export function queryAtMinute(seed: OfflineMatchSeed, p: TrajectoryQueryParams): TrajectoryQueryResult {
  const cur = seed.summary.current_minute;
  const added = p.added_time ?? clockAt(seed, p.minute)[1];
  const eng = buildEngine(seed, activeEvents(seed), liveStatsAt(seed, Math.min(p.minute, cur)), p.minute);
  const st = stateAt(seed, p.minute, eng);
  const given = definedOnly({
    home_goals: p.home_goals,
    away_goals: p.away_goals,
    home_reds: p.home_reds,
    away_reds: p.away_reds,
  });
  return trQuery(eng, Math.max(0, p.minute), { ...st, ...given }, added);
}

function ribbonPoint(
  minute: number,
  label: string,
  q: TrajectoryQueryResult,
  st: MatchStateSnapshot,
  eventId: string | null = null
): RibbonPoint {
  return {
    minute: pyRound(minute, 2),
    label,
    home_win: q.probabilities.home_win,
    draw: q.probabilities.draw,
    away_win: q.probabilities.away_win,
    home_goals: st.home_goals,
    away_goals: st.away_goals,
    home_reds: st.home_reds,
    away_reds: st.away_reds,
    event_id: eventId,
    is_post_event: eventId !== null,
  };
}

interface View {
  total: number;
  added: number;
  stats: LiveTacticalStats | null;
}

/** backend momentum.build_ribbon_and_markers, each point with what was known at its minute (`view`). */
function ribbonAndMarkers(
  eng: MatchEngine,
  currentMinute: number,
  homeTeam: string,
  awayTeam: string,
  currentOverride: MatchStateSnapshot | null,
  view: (t: number) => View
): { ribbon: RibbonPoint[]; markers: EventTimelineMarker[] } {
  const endMin = Math.max(0, currentMinute);
  const views = new Map<number, View>();
  const viewOf = (t: number) => {
    let v = views.get(t);
    if (!v) views.set(t, (v = view(t)));
    return v;
  };
  const labelAt = (t: number) => formatMinuteLabel(t, viewOf(t).total || eng.totalMinutes);
  const sortedEvents = eng.events
    .map((ev, i) => ({ ev, i }))
    .sort((a, b) => a.ev.minute + a.ev.added_minute - (b.ev.minute + b.ev.added_minute) || a.i - b.i)
    .map(({ ev }) => ev)
    .filter((ev) => ev.minute + ev.added_minute <= endMin + 1e-9);

  const samples = new Set<number>();
  for (let m = 0; m <= Math.trunc(endMin); m++) samples.add(m);
  samples.add(pyRound(endMin, 2));
  const byMinute = new Map<number, MatchEvent[]>();
  for (const ev of sortedEvents) {
    const t = pyRound(ev.minute + ev.added_minute, 2);
    byMinute.set(t, [...(byMinute.get(t) ?? []), ev]);
    samples.add(t);
  }

  const ribbon: RibbonPoint[] = [];
  const markers: EventTimelineMarker[] = [];
  let st: MatchStateSnapshot = { ...ZERO };
  const query = (t: number) => {
    const v = viewOf(t);
    return trQuery({ ...eng, totalMinutes: Math.max(1, Math.trunc(v.total)), liveStats: v.stats }, t, st, v.added);
  };

  for (const t of [...samples].sort((a, b) => a - b)) {
    const evsHere = byMinute.get(pyRound(t, 2)) ?? [];
    if (evsHere.length === 0) {
      // a custom match started mid-game without an event list: its entered score applies at the current minute
      if (currentOverride && Math.abs(t - endMin) <= 1e-6 && sortedEvents.length === 0) st = { ...currentOverride };
      ribbon.push(ribbonPoint(t, labelAt(t), query(t), st));
      continue;
    }

    ribbon.push(ribbonPoint(Math.max(0, t - 0.01), labelAt(t), query(t), st));
    for (const ev of evsHere) {
      const before = query(t);
      const next = { ...st };
      if (ev.type === "goal") {
        if (ev.team === "home") next.home_goals += 1;
        else next.away_goals += 1;
      } else if (ev.type === "red_card") {
        if (ev.team === "home") next.home_reds += 1;
        else next.away_reds += 1;
      }
      st = next;
      const after = query(t);
      const hSwing = pyRound(after.probabilities.home_win - before.probabilities.home_win, 6);
      const aSwing = pyRound(after.probabilities.away_win - before.probabilities.away_win, 6);
      const score = `${st.home_goals}-${st.away_goals}`;
      const lbl = eventMinuteLabel(ev.id, t, viewOf(t).total || eng.totalMinutes);
      const teamName = ev.team === "home" ? homeTeam : awayTeam;
      const player = ev.player ? ` ${ev.player}` : ` (${teamName})`;
      const icon = ev.type === "goal" ? "⚽" : "🟥";
      const isHome = ev.team === "home";
      const bPct = (isHome ? before.probabilities.home_win : before.probabilities.away_win) * 100;
      const aPct = (isHome ? after.probabilities.home_win : after.probabilities.away_win) * 100;
      const dPct = (isHome ? hSwing : aSwing) * 100;
      const sign = dPct >= 0 ? "+" : "";
      const shift = `${pyFixed(bPct, 1)}% → ${pyFixed(aPct, 1)}% (${sign}${pyFixed(dPct, 1)}%)`;
      const head = `${lbl} ${icon}${player} (${score}) — `;
      markers.push({
        event: ev,
        score_after: score,
        prob_before: before.probabilities,
        prob_after: after.probabilities,
        home_win_swing: hSwing,
        away_win_swing: aSwing,
        summary_vi: `${head}Xác suất ${teamName} thắng: ${shift}`,
        summary_en: `${head}${teamName} win prob: ${shift}`,
      });
    }
    ribbon.push(ribbonPoint(t, labelAt(t), query(t), st, evsHere[evsHere.length - 1].id));
  }
  return { ribbon, markers };
}

/**
 * backend EvaluatedSnapshot: one evaluation of a match at its current minute (engine, state, live statistics and
 * query, built once); the views derived from them are built on first use, so every panel at that minute agrees.
 */
export class MatchSnapshot {
  readonly minute: number;
  readonly events: MatchEvent[];
  readonly liveStats: LiveTacticalStats;
  readonly totalMinutes: number;
  readonly addedTime: number;
  readonly engine: MatchEngine;
  readonly state: MatchStateSnapshot;
  readonly query: TrajectoryQueryResult;
  private readonly timeline: MatchTimeline;
  private ribbonCache?: { ribbon: RibbonPoint[]; markers: EventTimelineMarker[] };
  private rosterCache?: PlayerProfile[];
  private analyticsCache?: MatchAnalyticsResponse;
  private readonly coachCache = new Map<TeamSide, CoachDecisionLabResponse>();

  constructor(readonly seed: OfflineMatchSeed) {
    this.minute = seed.summary.current_minute;
    this.timeline = timelineOf(seed);
    this.events = activeEvents(seed);
    this.liveStats = currentLiveStats(seed, this.timeline);
    [this.totalMinutes, this.addedTime] = clockAt(seed, this.minute);
    this.engine = buildEngine(seed, this.events, this.liveStats, this.minute);
    this.state = stateAt(seed, this.minute, this.engine);
    this.query = trQuery(this.engine, Math.max(0, this.minute), this.state, this.addedTime);
  }

  /** backend EvaluatedSnapshot.view_at: what the model knew at `minute`; at this snapshot's own minute, its own. */
  private view(minute: number): View {
    if (Math.abs(minute - this.minute) < 0.005 + 1e-9) {
      return { total: this.totalMinutes, added: this.addedTime, stats: this.liveStats };
    }
    const [total, added] = clockAt(this.seed, minute);
    return { total, added, stats: liveStatsAt(this.seed, minute, this.timeline) };
  }

  get ribbonAndMarkers(): { ribbon: RibbonPoint[]; markers: EventTimelineMarker[] } {
    if (!this.ribbonCache) {
      const s = this.seed.summary;
      this.ribbonCache = ribbonAndMarkers(
        this.engine,
        this.minute,
        s.home_team,
        s.away_team,
        this.events.length === 0 ? this.state : null,
        (t) => this.view(t)
      );
    }
    return this.ribbonCache;
  }

  get roster(): PlayerProfile[] {
    this.rosterCache ??= activeRosterAt(this.seed.roster, this.seed.substitutions, this.events, this.minute);
    return this.rosterCache;
  }

  /** backend ManagedMatch._build_summary. */
  summary(): MatchSummary {
    const s = this.seed.summary;
    const q = this.query;
    const sp = q.scoreline_prediction ?? null;
    return {
      ...s,
      lambda_home_pre: pyRound(s.lambda_home_pre * this.seed.rateMult.home, 3),
      lambda_away_pre: pyRound(s.lambda_away_pre * this.seed.rateMult.away, 3),
      current_minute: pyRound(this.minute, 1),
      total_minutes: this.totalMinutes,
      added_time: this.addedTime,
      state: this.state,
      probabilities: q.probabilities,
      most_likely_score: sp ? sp.most_likely_score : null,
      projected_final_goals: sp ? sp.projected_final_goals : null,
      auto_polling_seconds: s.mode === "external" && s.status === "live" ? 20 : null,
      feed_stale_seconds: null,
      feed_note_vi: s.feed_note_vi || null,
      feed_note_en: s.feed_note_en || null,
      live_stats: this.liveStats,
      radar: computeRadar(s, this.engine, q, this.addedTime, clockAt(this.seed, 0)),
    };
  }

  /** The real shoot-out's takers and winner are used only once it is reached (the final whistle has gone). */
  private get shootoutReached(): boolean {
    return this.minute >= this.seed.summary.total_minutes + this.seed.summary.added_time - 1e-9;
  }

  private get shootoutWinner(): TeamSide | null {
    return this.shootoutReached ? (this.seed.shootoutWinner ?? null) : null;
  }

  /** backend ManagedMatch.to_full_state. */
  fullState(): MatchFullStateResponse {
    const { ribbon, markers } = this.ribbonAndMarkers;
    return { match: this.summary(), events: this.events, markers, ribbon, current_query: this.query };
  }

  /** backend EvaluatedSnapshot.analytics. */
  analytics(): MatchAnalyticsResponse {
    if (this.analyticsCache) return this.analyticsCache;
    const seed = this.seed;
    const s = seed.summary;
    const { engine: eng, state: st, query: q, liveStats: stats } = this;
    const markers = this.ribbonAndMarkers.markers;
    const shots = activeShots(seed).map((sh) => ({ ...sh }));
    const lamH = s.lambda_home_pre * seed.rateMult.home;
    const lamA = s.lambda_away_pre * seed.rateMult.away;
    const bayes = bayesianSummary(lamH, lamA, this.minute, stats, s.home_team, s.away_team, this.totalMinutes, this.addedTime);
    const threat = goalThreat(eng.totalMinutes, q);
    const [zones, homeFin, awayFin] = zonesAndFinishing(shots, stats, st);
    const wave = momentumWave(this.minute, shots);
    const [board, mvp] = wpaLeaderboard(markers, shots, this.totalMinutes, {
      stateBefore: (m) => inferState(eng.events, m, false),
      queryAt: (m, state) => {
        const v = this.view(m);
        return trQuery({ ...eng, totalMinutes: Math.max(1, Math.trunc(v.total)), liveStats: v.stats }, Math.max(0, m), state, v.added);
      },
    });
    const takers = Object.keys(seed.shootoutTakers).length > 0 ? seed.shootoutTakers : null;
    const ko = knockoutQualification(
      q,
      lamH,
      lamA,
      s.knockout,
      this.totalMinutes,
      this.roster,
      this.shootoutReached ? takers : null,
      this.shootoutWinner
    );
    this.analyticsCache = {
      match_id: s.match_id,
      minute: pyRound(this.minute, 1),
      live_stats: stats,
      bayesian: bayes,
      goal_threat: threat,
      momentum_wave: wave,
      shots,
      pitch_zones: zones,
      home_finishing: homeFin,
      away_finishing: awayFin,
      wpa_leaderboard: board,
      mvp,
      knockout: ko,
      roster: this.roster,
    };
    return this.analyticsCache;
  }

  /** backend EvaluatedSnapshot.coach_lab. */
  coachLab(focusSide: TeamSide = "home"): CoachDecisionLabResponse {
    let hit = this.coachCache.get(focusSide);
    if (!hit) {
      const s = this.seed.summary;
      hit = coachLab(
        {
          matchId: s.match_id,
          engine: this.engine,
          query: this.query,
          homeTeam: s.home_team,
          awayTeam: s.away_team,
          knockout: s.knockout,
          roster: this.roster,
          shootoutWinner: this.shootoutWinner,
        },
        focusSide
      );
      this.coachCache.set(focusSide, hit);
    }
    return hit;
  }

  /** backend LiveMatchManager.simulate_swap without applying it: null when either player is not in the line-up. */
  simulateSwap(side: TeamSide, playerOutId: string, playerInId: string): PlayerSwapRecommendation | null {
    const roster = this.roster;
    const out = roster.find((p) => p.player_id === playerOutId);
    const inn = roster.find((p) => p.player_id === playerInId);
    if (!out || !inn) return null;
    return simulateSwap(this.engine, this.query, side, out, inn, this.seed.summary.knockout, roster, this.shootoutWinner);
  }

  /** backend ManagedMatch.to_broadcast_desk. */
  broadcastDesk(): BroadcastCasterDeskResponse {
    const s = this.seed.summary;
    const a = this.analytics();
    return casterDesk({
      matchId: s.match_id,
      homeTeam: s.home_team,
      awayTeam: s.away_team,
      homeShort: s.home_short,
      awayShort: s.away_short,
      engine: this.engine,
      query: this.query,
      liveStats: this.liveStats,
      bayesian: a.bayesian,
      markers: this.ribbonAndMarkers.markers,
      pitchZones: a.pitch_zones,
      homeFinishing: a.home_finishing,
      awayFinishing: a.away_finishing,
      mvp: a.mvp,
      knockout: a.knockout,
      knockoutConfig: s.knockout,
      goalThreat: a.goal_threat,
      coachLab: this.coachLab("home"),
      finished: s.status === "ft",
    });
  }
}

/** Mirror of ManagedMatch.to_full_state. */
export function buildFullState(seed: OfflineMatchSeed): MatchFullStateResponse {
  return new MatchSnapshot(seed).fullState();
}

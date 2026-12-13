// Offline mirror of a backend ManagedMatch (backend/app/services/live_feed_ingestor.py): event timeline, state,
// ribbon / markers (backend/app/engine/momentum.py) and the scrubber query (GET /matches/{id}/query).
import type {
  EventTimelineMarker,
  MatchEvent,
  MatchFullStateResponse,
  MatchStateSnapshot,
  MatchSummary,
  RibbonPoint,
  ShotEvent,
  TrajectoryQueryResult,
} from "@/types/match";
import { formatMinuteLabel, pyFixed, pyRound, trQuery, type EngineInputs } from "./engine";
import { computeRadar } from "./panels";

export interface OfflineMatchSeed {
  /** The summary fields that don't depend on the scrubbed minute (buildFullState computes the rest). */
  summary: Omit<MatchSummary, "state" | "probabilities" | "most_likely_score" | "projected_final_goals">;
  allEvents: MatchEvent[];
  shots: ShotEvent[];
  /** Score / red cards entered when the match was created (backend manual_state_override). */
  manualStateOverride: MatchStateSnapshot | null;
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
  events: MatchEvent[];
}

// Timeline order keeping 45'+ stoppage inside the first half while allowing 90'+ / 120'+ stoppage
function effectiveMinute(ev: MatchEvent, totalMinutes: number): number {
  return ev.minute >= totalMinutes ? ev.minute + ev.added_minute : ev.minute;
}

function activeEvents(seed: OfflineMatchSeed): MatchEvent[] {
  const total = seed.summary.total_minutes;
  return [...seed.allEvents]
    .sort((a, b) => effectiveMinute(a, total) - effectiveMinute(b, total) || a.added_minute - b.added_minute)
    .filter((ev) => effectiveMinute(ev, total) <= seed.summary.current_minute + 1e-9);
}

// The engine sees first-half stoppage events at 45' rather than 45 + added_minute
function normalizedEventsForEngine(events: MatchEvent[], totalMinutes: number): MatchEvent[] {
  return events.map((ev) => (ev.minute < totalMinutes && ev.added_minute > 0 ? { ...ev, added_minute: 0 } : ev));
}

function buildEngine(seed: OfflineMatchSeed): MatchEngine {
  const s = seed.summary;
  return {
    lambdaHomePre: s.lambda_home_pre,
    lambdaAwayPre: s.lambda_away_pre,
    totalMinutes: s.total_minutes,
    liveStats: s.live_stats,
    events: normalizedEventsForEngine(activeEvents(seed), s.total_minutes).sort(
      (a, b) => a.minute - b.minute || a.added_minute - b.added_minute
    ),
  };
}

function inferStateAtMinute(events: MatchEvent[], minute: number): MatchStateSnapshot {
  const st: MatchStateSnapshot = { home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 };
  for (const ev of events) {
    if (ev.minute + ev.added_minute > minute + 1e-9) continue;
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

/** backend TrajectoryEngine.query: unset state fields are inferred from the events up to `minute`. */
function queryEngine(eng: MatchEngine, minute: number, state: Partial<MatchStateSnapshot>, addedTime: number) {
  const t = Math.max(0, minute);
  const inferred = inferStateAtMinute(eng.events, t);
  return trQuery(eng, t, { ...inferred, ...definedOnly(state) }, addedTime);
}

function definedOnly(state: Partial<MatchStateSnapshot>): Partial<MatchStateSnapshot> {
  return Object.fromEntries(Object.entries(state).filter(([, v]) => v !== undefined && v !== null));
}

/** Mirror of ManagedMatch.state_at: the one place that decides between logged events and the manual / feed state
 * (the state now: from the current minute on it wins wherever it is ahead of the events; all there is without events). */
function stateAt(seed: OfflineMatchSeed, minute: number): MatchStateSnapshot {
  const ov = seed.manualStateOverride;
  if (ov && seed.allEvents.length === 0) return ov;
  const inferred = inferStateAtMinute(buildEngine(seed).events, minute);
  if (!ov || minute < seed.summary.current_minute) return inferred;
  return {
    home_goals: Math.max(inferred.home_goals, ov.home_goals),
    away_goals: Math.max(inferred.away_goals, ov.away_goals),
    home_reds: Math.max(inferred.home_reds, ov.home_reds),
    away_reds: Math.max(inferred.away_reds, ov.away_reds),
  };
}

function currentStateSnapshot(seed: OfflineMatchSeed): MatchStateSnapshot {
  return stateAt(seed, seed.summary.current_minute);
}

/** Mirror of LiveMatchManager.query_match_minute (the ribbon scrubber): given fields replace the state at `minute`. */
export function queryAtMinute(seed: OfflineMatchSeed, p: TrajectoryQueryParams): TrajectoryQueryResult {
  const added = p.added_time ?? seed.summary.added_time;
  const given = definedOnly({
    home_goals: p.home_goals,
    away_goals: p.away_goals,
    home_reds: p.home_reds,
    away_reds: p.away_reds,
  });
  return queryEngine(buildEngine(seed), p.minute, { ...stateAt(seed, p.minute), ...given }, added);
}

function ribbonPoint(
  minute: number,
  labelMinute: number,
  totalMinutes: number,
  q: TrajectoryQueryResult,
  st: MatchStateSnapshot,
  eventId: string | null = null
): RibbonPoint {
  return {
    minute: pyRound(minute, 2),
    label: formatMinuteLabel(labelMinute, totalMinutes),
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

// backend momentum.build_ribbon_and_markers
function ribbonAndMarkers(
  eng: MatchEngine,
  currentMinute: number,
  homeTeam: string,
  awayTeam: string,
  addedTime: number,
  currentOverride: MatchStateSnapshot | null
): { ribbon: RibbonPoint[]; markers: EventTimelineMarker[] } {
  const total = eng.totalMinutes;
  const endMin = Math.max(0, currentMinute);
  const sortedEvents = [...eng.events]
    .sort((a, b) => a.minute + a.added_minute - (b.minute + b.added_minute))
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
  let st: MatchStateSnapshot = { home_goals: 0, away_goals: 0, home_reds: 0, away_reds: 0 };
  const query = (t: number) => trQuery(eng, t, st, addedTime);

  for (const t of [...samples].sort((a, b) => a - b)) {
    const evsHere = byMinute.get(pyRound(t, 2)) ?? [];
    if (evsHere.length === 0) {
      // a custom match started mid-game without an event list: its entered score applies at the current minute
      if (currentOverride && Math.abs(t - endMin) <= 1e-6 && sortedEvents.length === 0) st = { ...currentOverride };
      ribbon.push(ribbonPoint(t, t, total, query(t), st));
      continue;
    }

    ribbon.push(ribbonPoint(Math.max(0, t - 0.01), t, total, query(t), st));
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
      const lbl = formatMinuteLabel(t, total);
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
    ribbon.push(ribbonPoint(t, t, total, query(t), st, evsHere[evsHere.length - 1].id));
  }
  return { ribbon, markers };
}

/** Mirror of ManagedMatch.to_full_state. */
export function buildFullState(seed: OfflineMatchSeed): MatchFullStateResponse {
  const s = seed.summary;
  const eng = buildEngine(seed);
  const st = currentStateSnapshot(seed);
  const q = trQuery(eng, s.current_minute, st, s.added_time);
  const active = activeEvents(seed);
  const { ribbon, markers } = ribbonAndMarkers(
    eng,
    s.current_minute,
    s.home_team,
    s.away_team,
    s.added_time,
    active.length === 0 ? st : null
  );
  const sp = q.scoreline_prediction;
  return {
    match: {
      ...s,
      state: st,
      probabilities: q.probabilities,
      most_likely_score: sp?.most_likely_score ?? null,
      projected_final_goals: sp?.projected_final_goals ?? null,
      radar: computeRadar(s, eng, q),
    },
    events: active,
    markers,
    ribbon,
    current_query: q,
  };
}

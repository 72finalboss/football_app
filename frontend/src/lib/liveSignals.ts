import type { MatchSummary } from "@/types/match";

export interface LiveSignals {
  hottestTension: MatchSummary;
  biggestUpset: MatchSummary;
  topSurge: MatchSummary;
}

/**
 * The lobby strip's three highlights, from the matches in play; when none is, from the replays and the matches still to
 * play. Never from a match that is over: a finished one keeps its upset score for good (100 when the favourite did not
 * win), so it would stay there. Null when there is nothing to show.
 */
export function liveSignals(matches: MatchSummary[]): LiveSignals | null {
  const inPlay = matches.filter((m) => m.mode === "external" && m.status === "live");
  const pool = inPlay.length > 0 ? inPlay : matches.filter((m) => m.status !== "ft" && !m.called_off);
  if (pool.length === 0) return null;
  const top = (score: (m: MatchSummary) => number) => pool.reduce((best, m) => (score(m) > score(best) ? m : best));
  return {
    hottestTension: top((m) => m.radar.late_goal_tension_10m),
    biggestUpset: top((m) => m.radar.upset_score),
    topSurge: top((m) => m.radar.tactical_surge_mult),
  };
}

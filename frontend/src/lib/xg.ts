import type { LiveTacticalStats } from "@/types/match";

/** backend bayesian_live_stats.xg_known: false when shots or goals were counted but the feed sent no xG (ESPN), so
 * that its 0.00 means "unknown" and is shown as "—". */
export function xgKnown(stats: LiveTacticalStats, score: { home_goals: number; away_goals: number }): boolean {
  if (stats.home_xg > 0 || stats.away_xg > 0) return true;
  return stats.home_shots + stats.away_shots + score.home_goals + score.away_goals === 0;
}

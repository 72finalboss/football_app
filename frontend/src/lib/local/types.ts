// Matches this device plays and keeps for itself: nothing here is sent to the server, so no other viewer sees it.
import type { LiveTacticalStats, MatchEvent, MatchStateSnapshot, ShotEvent } from "@/types/match";
import type { OfflineMatchSeed } from "@/lib/offline/match";

/** Custom matches and sandboxes made on this device. */
export const LOCAL_ID_PREFIX = "local-";
/** StatsBomb replays: the server serves their data, and each viewer plays them on their own device. */
export const REPLAY_ID_PREFIX = "sb-";

/** A match played on this device (never changed on the server): a custom match, a sandbox or a replay. */
export function isLocalMatchId(matchId: string): boolean {
  return matchId.startsWith(LOCAL_ID_PREFIX) || matchId.startsWith(REPLAY_ID_PREFIX);
}

/**
 * The state before a goal, red card or shot was logged, restored by VAR undo (the backend's VarStateSnapshot, as
 * ManagedMatch.push_var_snapshot took it).
 */
export interface VarCheckpoint {
  labelVi: string;
  labelEn: string;
  events: MatchEvent[];
  shots: ShotEvent[];
  manualStateOverride: MatchStateSnapshot | null;
  manualStatsOverride: LiveTacticalStats | null;
  /** as in the seed (missing in matches saved by an older version) */
  overrideFrom?: number;
  /** The corrections by hand the change dropped: those after its minute (the match's own, from an older version). */
  statsEdits?: OfflineMatchSeed["statsEdits"];
  /**
   * The feed's statistics after the change's minute, as they were, and how many came before them. Not the whole
   * history: it would be saved once per undo point (missing in matches saved by an older version).
   */
  laterStats?: OfflineMatchSeed["statsHistory"];
  statsKept?: number;
}

/**
 * custom: made here from a form. sandbox: a copy of a live server match, to try the controls on. replay: a StatsBomb
 * replay, played here (its data comes from the server once).
 */
export type LocalMatchKind = "custom" | "sandbox" | "replay";

export interface LocalMatch {
  /** `local-…` for custom matches and sandboxes; a replay keeps its server id (`sb-…`) */
  id: string;
  kind: LocalMatchKind;
  /** a sandbox: the server match it copies, the minute it was copied at and when */
  origin: { matchId: string; minute: number; copiedAt: string } | null;
  /** the match as it was made or copied: Reset goes back to it */
  original: OfflineMatchSeed;
  /** the match now */
  seed: OfflineMatchSeed;
  /** newest last; at most VAR_CHECKPOINTS_KEPT */
  varCheckpoints: VarCheckpoint[];
  createdAt: string;
  /** the last change: the match changed least recently is dropped first when the device keeps too many */
  updatedAt: string;
}

/** How many VAR checkpoints a match keeps (backend ManagedMatch.push_var_snapshot). */
export const VAR_CHECKPOINTS_KEPT = 20;

// Keeps this device's matches across reloads and app restarts: one localStorage entry per match, so saving one match
// rewrites only that match. Web, Android and iOS builds all keep localStorage in the app's own storage.
import type { OfflineMatchSeed, StatsEdit } from "@/lib/offline/match";
import type { LocalMatch, VarCheckpoint } from "./types";

const KEY_PREFIX = "liveprob.local.v1:";
/** The most matches kept: past it, the match changed least recently is dropped. */
export const MAX_LOCAL_MATCHES = 30;

/** The part of the Web Storage API the store uses (tests pass a Map-backed one). */
export interface KeyValueStorage {
  readonly length: number;
  key(index: number): string | null;
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface LocalStore {
  load(id: string): LocalMatch | null;
  /** every match kept, changed most recently first */
  list(): LocalMatch[];
  /** false when the match does not fit even after dropping every other match (it then lives in memory only) */
  save(match: LocalMatch): boolean;
  remove(id: string): void;
}

// Matches saved by an older version: some fields were missing, and there was one correction by hand, not a list
type SavedEdits = { statsEdits?: StatsEdit | StatsEdit[] };
type SavedSeed = Omit<OfflineMatchSeed, "statsEdits" | "shootoutWinner"> & Partial<Pick<OfflineMatchSeed, "shootoutWinner">> & SavedEdits;
type SavedCheckpoint = Omit<VarCheckpoint, "statsEdits" | "laterStats" | "statsKept"> &
  Partial<Pick<VarCheckpoint, "laterStats" | "statsKept">> &
  SavedEdits;
type SavedMatch = Omit<LocalMatch, "seed" | "original" | "varCheckpoints"> & {
  seed: SavedSeed;
  original: SavedSeed;
  varCheckpoints: SavedCheckpoint[];
};

function isSavedMatch(v: unknown): v is SavedMatch {
  const m = v as SavedMatch | null;
  return Boolean(m && typeof m.id === "string" && m.seed?.summary && m.original?.summary && Array.isArray(m.varCheckpoints));
}

/** A match as this version keeps it, whichever version saved it. Nothing else knows the older formats. */
function upgraded(saved: SavedMatch): LocalMatch {
  const edits = (of: SavedEdits): StatsEdit[] => [of.statsEdits ?? []].flat();
  const seed = (s: SavedSeed): OfflineMatchSeed => ({ ...s, statsEdits: edits(s), shootoutWinner: s.shootoutWinner ?? null });
  return {
    ...saved,
    seed: seed(saved.seed),
    original: seed(saved.original),
    varCheckpoints: saved.varCheckpoints.map((cp) => ({
      ...cp,
      statsEdits: edits(cp),
      // an undo point that says nothing about the feed's statistics cut none: all of them stay
      laterStats: cp.laterStats ?? [],
      statsKept: cp.statsKept ?? Number.MAX_SAFE_INTEGER,
    })),
  };
}

export function createLocalStore(storage: KeyValueStorage | null): LocalStore {
  const keys = (): string[] => {
    if (!storage) return [];
    const out: string[] = [];
    for (let i = 0; i < storage.length; i++) {
      const k = storage.key(i);
      if (k?.startsWith(KEY_PREFIX)) out.push(k);
    }
    return out;
  };

  const read = (key: string): LocalMatch | null => {
    try {
      const parsed: unknown = JSON.parse(storage?.getItem(key) ?? "null");
      return isSavedMatch(parsed) ? upgraded(parsed) : null;
    } catch {
      return null;
    }
  };

  const list = (): LocalMatch[] =>
    keys()
      .map(read)
      .filter((m): m is LocalMatch => m !== null)
      .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));

  // the match changed least recently, other than `keep`
  const dropOldest = (keep: string): boolean => {
    const others = list().filter((m) => m.id !== keep);
    const oldest = others[others.length - 1];
    if (!oldest) return false;
    storage?.removeItem(KEY_PREFIX + oldest.id);
    return true;
  };

  return {
    load: (id) => read(KEY_PREFIX + id),
    list,
    save(match) {
      if (!storage) return false;
      const key = KEY_PREFIX + match.id;
      if (storage.getItem(key) === null) {
        let count = keys().length;
        while (count >= MAX_LOCAL_MATCHES && dropOldest(match.id)) count--;
      }
      const text = JSON.stringify(match);
      for (;;) {
        try {
          storage.setItem(key, text);
          return true;
        } catch {
          // storage full: make room by dropping the match changed least recently, then try again
          if (!dropOldest(match.id)) return false;
        }
      }
    },
    remove(id) {
      storage?.removeItem(KEY_PREFIX + id);
    },
  };
}

/** The browser's localStorage, or null where there is none (server rendering, storage disabled). */
export function browserStorage(): KeyValueStorage | null {
  try {
    return typeof window !== "undefined" && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

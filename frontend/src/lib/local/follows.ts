// The ESPN matches this device follows privately: imported by id or URL, or found by its own sync filter. The server
// keeps those off the shared list and serves each to the devices that ask for it (`GET /matches?follow=`): this list
// is what this device asks for.
import { browserStorage, type KeyValueStorage } from "./store";

const KEY = "liveprob.follows.v1";
/** The most follows kept (as many as the server keeps in all): past it, the oldest is dropped. */
export const MAX_FOLLOWS = 40;
/** A follow is forgotten this long after it was last added (the server drops it sooner unless a device asks). */
export const FOLLOW_DAYS = 3;

export interface Follow {
  matchId: string;
  addedAt: string;
}

export class FollowList {
  constructor(
    private readonly storage: KeyValueStorage | null,
    private readonly now: () => Date = () => new Date()
  ) {}

  private read(): Follow[] {
    let raw: unknown;
    try {
      raw = JSON.parse(this.storage?.getItem(KEY) ?? "[]");
    } catch {
      return [];
    }
    if (!Array.isArray(raw)) return [];
    const since = this.now().getTime() - FOLLOW_DAYS * 86_400_000;
    return raw.filter(
      (f): f is Follow =>
        typeof f?.matchId === "string" && typeof f?.addedAt === "string" && Date.parse(f.addedAt) >= since
    );
  }

  private write(list: Follow[]): void {
    try {
      this.storage?.setItem(KEY, JSON.stringify(list));
    } catch {
      // storage full or unavailable: the follows last as long as the page
    }
  }

  /** the followed match ids, oldest first */
  ids(): string[] {
    return this.read().map((f) => f.matchId);
  }

  has(matchId: string): boolean {
    return this.read().some((f) => f.matchId === matchId);
  }

  /** Follow these matches (again: a match followed before counts as added now). */
  add(matchIds: string[]): void {
    if (matchIds.length === 0) return;
    const addedAt = this.now().toISOString();
    const fresh = new Set(matchIds);
    const kept = this.read().filter((f) => !fresh.has(f.matchId));
    this.write([...kept, ...[...fresh].map((matchId) => ({ matchId, addedAt }))].slice(-MAX_FOLLOWS));
  }

  remove(matchId: string): void {
    this.write(this.read().filter((f) => f.matchId !== matchId));
  }
}

export const followList = new FollowList(browserStorage());

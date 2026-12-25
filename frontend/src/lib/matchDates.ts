// How far back the lobby goes and in what order, chosen by this viewer and remembered on this device. The server keeps
// every match; the choice only decides which ones it sends (`GET /matches?since=`).
import { browserStorage, type KeyValueStorage } from "@/lib/local/store";
import type { Language, MatchSummary } from "@/types/match";

const KEY = "liveprob.matchDates.v1";
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** Days back from today (0: from today on), a first day ("2026-12-01"), or "all". */
export type DateRange = number | string;
export type DateOrder = "newest" | "oldest";

export interface MatchDates {
  range: DateRange;
  order: DateOrder;
}

export const RANGE_DAYS = [0, 3, 7, 30] as const;
export const DEFAULT_DATES: MatchDates = { range: 7, order: "newest" };

/** The day as this device's calendar has it ("2026-12-01"), as a date input reads and writes it. */
export function dayOf(when: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
}

/** The first moment shown (midnight on this device), or null for every match. */
export function sinceOf(range: DateRange, now: Date = new Date()): Date | null {
  if (typeof range === "number") return new Date(now.getFullYear(), now.getMonth(), now.getDate() - range);
  const day = new Date(DAY.test(range) ? `${range}T00:00:00` : NaN);
  return Number.isNaN(day.getTime()) ? null : day;
}

// a match not started this long after its kick-off time will not start then, even when its feed does not say it was
// called off (the server stops asking about it then too, `KICKOFF_PICKUP_WINDOW`)
const LATE_KICKOFF_MS = 3 * 3_600_000;

/**
 * The matches in play first and those without a kick-off (replays) last. Between them, "newest": the next to kick off,
 * then the last played (or called off); "oldest": by date.
 */
export function byKickoff(matches: MatchSummary[], order: DateOrder, now: Date = new Date()): MatchSummary[] {
  const newest = order === "newest";
  const time = (m: MatchSummary) => (m.kickoff ? Date.parse(m.kickoff) : 0);
  const toCome = (m: MatchSummary) =>
    m.status === "pre_match" && !m.called_off && time(m) > now.getTime() - LATE_KICKOFF_MS;
  const group = (m: MatchSummary) => {
    if (m.mode === "external" && m.status === "live") return 0;
    if (!m.kickoff) return 3;
    return newest && !toCome(m) ? 2 : 1;
  };
  return [...matches].sort((a, b) => {
    const g = group(a);
    return g - group(b) || (newest && g === 2 ? time(b) - time(a) : time(a) - time(b));
  });
}

/** "20/12 22:00" on this device's clock, with the year when it is not this one. */
export function kickoffText(kickoff: string, lang: Language, now: Date = new Date()): string {
  const when = new Date(kickoff);
  const pad = (n: number) => String(n).padStart(2, "0");
  const day =
    lang === "vi"
      ? `${pad(when.getDate())}/${pad(when.getMonth() + 1)}`
      : when.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const year = when.getFullYear() === now.getFullYear() ? "" : `${lang === "vi" ? "/" : " "}${when.getFullYear()}`;
  return `${day}${year} ${pad(when.getHours())}:${pad(when.getMinutes())}`;
}

export function loadMatchDates(storage: KeyValueStorage | null = browserStorage()): MatchDates {
  try {
    const { range, order } = JSON.parse(storage?.getItem(KEY) ?? "{}") as Partial<MatchDates>;
    const known = range === "all" || RANGE_DAYS.some((d) => d === range) || (typeof range === "string" && sinceOf(range));
    return {
      range: known ? (range as DateRange) : DEFAULT_DATES.range,
      order: order === "oldest" ? "oldest" : DEFAULT_DATES.order,
    };
  } catch {
    return DEFAULT_DATES;
  }
}

export function saveMatchDates(dates: MatchDates, storage: KeyValueStorage | null = browserStorage()): void {
  try {
    storage?.setItem(KEY, JSON.stringify(dates));
  } catch {
    // storage full or unavailable: the choice lasts as long as the page
  }
}

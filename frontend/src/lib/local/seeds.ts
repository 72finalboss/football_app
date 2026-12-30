// How this device's matches are made: a custom match from the form, a sandbox copied from a server match, a replay
// from the data the server serves for it.
import type {
  CustomMatchCreateRequest,
  KnockoutConfig,
  LiveTacticalStats,
  MatchEvent,
  MatchSeed,
  MatchStateSnapshot,
  PlayerProfile,
  TeamSide,
} from "@/types/match";
import { DEFAULT_ADDED_TIME, GLOBAL_GOALS, convertSeasonStats } from "@/lib/offline/engine";
import { seedFromApi, type OfflineMatchSeed } from "@/lib/offline/match";
import { pyFixed, pyRound } from "@/lib/offline/pyformat";
import { parseRosterCsv } from "@/lib/offline/roster";
import { LOCAL_ID_PREFIX, type LocalMatch, type LocalMatchKind } from "./types";

/** A new id for a match made on this device. */
export function newLocalId(): string {
  const bytes = new Uint8Array(6);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) crypto.getRandomValues(bytes);
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  return LOCAL_ID_PREFIX + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** A short random id for an event or shot logged on this device (the backend's uuid4().hex[:6]). */
export function shortId(): string {
  return newLocalId().slice(LOCAL_ID_PREFIX.length, LOCAL_ID_PREFIX.length + 6);
}

function newLocalMatch(
  id: string,
  kind: LocalMatchKind,
  seed: OfflineMatchSeed,
  origin: LocalMatch["origin"],
  now: string
): LocalMatch {
  return { id, kind, origin, original: seed, seed, varCheckpoints: [], createdAt: now, updatedAt: now };
}

const NO_STATS: LiveTacticalStats = {
  home_xg: 0,
  away_xg: 0,
  home_shots: 0,
  away_shots: 0,
  home_sot: 0,
  away_sot: 0,
  home_possession: 50,
  away_possession: 50,
  home_corners: 0,
  away_corners: 0,
  home_shots_10m: 0,
  away_shots_10m: 0,
  home_xg_5m_decay: 0,
  away_xg_5m_decay: 0,
  home_xg_15m_decay: 0,
  away_xg_15m_decay: 0,
  home_box_shots_15m: 0,
  away_box_shots_15m: 0,
  home_field_tilt_15m: null,
};

// backend KnockoutConfig's defaults
const NO_KNOCKOUT: KnockoutConfig = {
  enabled: false,
  is_two_leg: false,
  first_leg_home_goals: 0,
  first_leg_away_goals: 0,
  home_penalty_skill: 0.5,
};

/** backend managed_match._make_short */
export function shortName(name: string): string {
  const known: Record<string, string> = {
    spain: "ESP",
    england: "ENG",
    germany: "GER",
    argentina: "ARG",
    france: "FRA",
    "ac milan": "MIL",
    liverpool: "LIV",
    "real madrid": "RMA",
  };
  const low = name.trim().toLowerCase();
  if (known[low]) return known[low];
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    const code = words
      .slice(0, 3)
      .map((w) => w[0])
      .join("")
      .toUpperCase();
    if (code.length >= 2) return code;
  }
  const letters = [...name].filter((ch) => /[\p{L}\p{N}]/u.test(ch)).join("");
  return (letters.slice(0, 3) || "FC").toUpperCase();
}

type PlayerProfileInput = NonNullable<CustomMatchCreateRequest["roster"]>[number];

/** A player profile as sent (defaulted fields optional) with backend PlayerProfile's defaults filled in. */
export function withProfileDefaults(p: PlayerProfileInput): PlayerProfile {
  return {
    jersey: null,
    position: "MF",
    position_known: true,
    is_starter: true,
    is_on_pitch: true,
    minutes_played: 0,
    fatigue_factor: 1,
    source: "statsbomb",
    ...p,
  };
}

/** A custom match from the form (what the backend's create_custom_match made, kept on this device instead). */
export function customMatch(req: CustomMatchCreateRequest, id: string, now: string): LocalMatch {
  const solved =
    req.home_season_stats && req.away_season_stats ? convertSeasonStats(req.home_season_stats, req.away_season_stats) : null;
  // nothing known about the teams -> the fitted average home / away goals
  const lamH = solved ? solved.lambda_home_pre : req.lambda_home_pre || GLOBAL_GOALS[0];
  const lamA = solved ? solved.lambda_away_pre : req.lambda_away_pre || GLOBAL_GOALS[1];
  // the request schema's defaults
  const addedTime = req.added_time ?? DEFAULT_ADDED_TIME;
  const initialMinute = Math.min(90 + addedTime, req.initial_minute ?? 0);
  const start: MatchStateSnapshot = {
    home_goals: req.home_goals ?? 0,
    away_goals: req.away_goals ?? 0,
    home_reds: req.home_reds ?? 0,
    away_reds: req.away_reds ?? 0,
  };

  // the score / red cards at the start minute become events (their exact minutes are unknown: spread evenly up to the
  // start minute, all at 0' for a match that starts there), so goals logged later add to them
  const seedEvents: MatchEvent[] = [];
  const counts: [number, MatchEvent["type"], TeamSide, string][] = [
    [start.home_goals, "goal", "home", "hg"],
    [start.away_goals, "goal", "away", "ag"],
    [start.home_reds, "red_card", "home", "hr"],
    [start.away_reds, "red_card", "away", "ar"],
  ];
  const totalItems = counts.reduce((acc, [n]) => acc + n, 0);
  if (totalItems > 0) {
    const spacing = Math.max(1, initialMinute / (totalItems + 1));
    let cursor = spacing;
    for (const [n, type, team, tag] of counts) {
      for (let k = 0; k < n; k++) {
        seedEvents.push({
          id: `${id}-${tag}-${k}`,
          minute: pyRound(Math.min(initialMinute, cursor), 1),
          added_minute: 0,
          type,
          team,
          player: team === "home" ? req.home_team : req.away_team,
          detail_vi: "",
          detail_en: "",
        });
        cursor += spacing;
      }
    }
  }

  const roster = req.roster?.length
    ? req.roster.map(withProfileDefaults)
    : req.roster_csv
      ? parseRosterCsv(req.roster_csv, req.home_team, req.away_team)
      : [];
  const lam = `λ₀ = (${pyFixed(lamH, 2)}, ${pyFixed(lamA, 2)})`;
  const seed: OfflineMatchSeed = {
    summary: {
      match_id: id,
      mode: "custom",
      league_vi: req.league_vi ?? "Trận Đấu Tự Tạo",
      league_en: req.league_en ?? "Custom Match Tracker",
      home_team: req.home_team.trim(),
      away_team: req.away_team.trim(),
      home_short: shortName(req.home_team),
      away_short: shortName(req.away_team),
      home_color: "#10B981",
      away_color: "#F97316",
      lambda_home_pre: lamH,
      lambda_away_pre: lamA,
      current_minute: initialMinute,
      total_minutes: 90,
      added_time: addedTime,
      status: req.auto_tick ? "live" : "paused",
      playback_speed: 1,
      telemetry_source: solved ? "season_stats" : "custom_xg",
      auto_polling_seconds: null,
      feed_stale_seconds: null,
      feed_note_vi: null,
      feed_note_en: null,
      headline_vi: `${lam} · Dự báo tỉ số chính xác & ghi nhận cú sút trên sân!`,
      headline_en: `${lam} · Live Exact Scoreline forecast & tap-on-pitch shot logger!`,
      live_stats: NO_STATS,
      knockout: { ...NO_KNOCKOUT, ...req.knockout },
      radar: { upset_score: 0, late_goal_tension_10m: 0, tactical_surge_mult: 1, tactical_surge_team: "", tags: [] },
      var_rollback_depth: 0,
      var_rollback_count: 0,
      last_var_notice_vi: "",
      last_var_notice_en: "",
      prior: null,
      kickoff: null,
      called_off: null,
    },
    allEvents: seedEvents,
    shots: [],
    manualStateOverride: null,
    manualStatsOverride: null,
    statsEdits: [],
    minuteTelemetry: {},
    statsHistory: [],
    roster,
    substitutions: [],
    shootoutTakers: {},
    shootoutWinner: null,
    rateMult: { home: 1, away: 1 },
    shootout: false,
  };
  return newLocalMatch(id, "custom", seed, null, now);
}

/**
 * A sandbox: this device's own copy of a server match, at the minute it was copied. It keeps the match's mode, so it
 * shows exactly what the match showed then; from there only this device changes it. A live match's copy starts paused.
 */
export function sandboxOf(sent: MatchSeed, id: string, now: string): LocalMatch {
  const seed = seedFromApi(sent);
  const summary = { ...seed.summary, match_id: id, status: seed.summary.status === "live" ? "paused" : seed.summary.status };
  const origin = { matchId: sent.summary.match_id, minute: sent.current_minute, copiedAt: now };
  return newLocalMatch(id, "sandbox", { ...seed, summary }, origin, now);
}

/** A replay to play on this device, from the data the server serves for it (it keeps its server id). */
export function replayOf(sent: MatchSeed, now: string): LocalMatch {
  return newLocalMatch(sent.summary.match_id, "replay", seedFromApi(sent), null, now);
}

// Offline mirror of the backend's line-up handling: parse_roster_csv and ManagedMatch.active_roster_at_minute
// (backend/app/services/managed_match.py), compute_player_fatigue_factor (tactical_coach.py) and the position
// baselines (player_profiles.py).
import type { MatchEvent, PlayerPosition, PlayerProfile, TeamSide } from "@/types/match";
import CAL from "./calibrated_params.json";
import { pyRound } from "./pyformat";

/** A substitution from the feed (backend ManagedMatch.substitutions). */
export interface Substitution {
  minute: number;
  team: TeamSide;
  player_out: string;
  player_in: string;
}

const POSITIONS: readonly PlayerPosition[] = ["GK", "DF", "MF", "FW"];

/** Physical output kept after `minutesPlayed` on the pitch (fitted on StatsBomb pressing rates). */
export function fatigueFactor(minutesPlayed: number): number {
  const onset = CAL.fatigue_onset_minute;
  if (minutesPlayed <= onset) return 1;
  const decay = CAL.fatigue_decay_per_35m * ((minutesPlayed - onset) / 35);
  return pyRound(Math.max(CAL.fatigue_floor, Math.min(1, 1 - decay)), 4);
}

/** backend player_profiles.default_profile_fields for one of the four positions. */
function positionDefaults(position: PlayerPosition) {
  const b = CAL.player_position_baselines[position];
  return {
    xg_per90: pyRound(b.xg_per90, 4),
    xa_per90: pyRound(b.xa_per90, 4),
    penalty_conversion: pyRound(CAL.shot_xg_logistic.penalty_conversion_rate, 4),
    gk_penalty_save_pct: pyRound(CAL.shootout.keeper_save_share, 4),
  };
}

/** One CSV line as Python's csv.reader reads it (comma separated, "" quoting). */
function csvRow(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"' && cur === "") quoted = true;
    else if (ch === ",") {
      out.push(cur);
      cur = "";
    } else cur += ch;
  }
  out.push(cur);
  return out;
}

const DECIMAL = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;

/**
 * backend parse_roster_csv: lines `team,name,position,is_starter[,xg_per90,xa_per90,penalty_conversion]`; missing or
 * out-of-range numbers are the calibrated position baselines and penalty rate.
 */
export function parseRosterCsv(csvText: string, homeTeam = "Home", awayTeam = "Away"): PlayerProfile[] {
  const lines = (csvText || "")
    .split(/\r\n|\r|\n/)
    .map((ln) => ln.trim())
    .filter((ln) => ln && !ln.startsWith("#"));
  if (lines.length === 0) return [];
  const rows = lines.map(csvRow);
  const head = rows[0][0].toLowerCase();
  const start = head.includes("team") || head.includes("side") ? 1 : 0;

  const num = (r: string[], i: number, dflt: number, lo: number, hi: number) => {
    const raw = r.length > i ? r[i].trim() : "";
    if (!raw || !DECIMAL.test(raw)) return dflt;
    const v = Number(raw);
    return lo <= v && v <= hi ? v : dflt; // out-of-range input is ignored, not clipped
  };

  const out: PlayerProfile[] = [];
  rows.slice(start).forEach((row, i) => {
    const idx = i + 1;
    if (row.length < 2) return;
    const rawT = row[0].trim().toLowerCase();
    const side: TeamSide = ["home", "h", "1", homeTeam.toLowerCase()].includes(rawT)
      ? "home"
      : ["away", "a", "2", awayTeam.toLowerCase()].includes(rawT)
        ? "away"
        : "home";
    const name = row[1].trim();
    if (!name) return;
    const posRaw = (row.length > 2 ? row[2].trim().toUpperCase() : "MF") || "MF";
    const pos = (POSITIONS as readonly string[]).includes(posRaw) ? (posRaw as PlayerPosition) : "MF";
    const stRaw = row.length > 3 ? row[3].trim().toLowerCase() : "true";
    const isStarter = ["1", "true", "yes", "starter", "xi", "y"].includes(stRaw);
    const base = positionDefaults(pos);
    out.push({
      player_id: `csv-${side}-${idx}`,
      name,
      team: side,
      jersey: idx,
      position: pos,
      position_known: true,
      is_starter: isStarter,
      is_on_pitch: isStarter,
      minutes_played: 0,
      fatigue_factor: 1,
      xg_per90: num(row, 4, base.xg_per90, 0, 3.5),
      xa_per90: num(row, 5, base.xa_per90, 0, 3.5),
      penalty_conversion: num(row, 6, base.penalty_conversion, 0, 1),
      gk_penalty_save_pct: base.gk_penalty_save_pct,
      source: "csv_custom",
    });
  });
  return out;
}

/**
 * backend ManagedMatch.active_roster_at_minute: who is on the pitch at `currentMinute` (substitutions made by then,
 * players sent off among `activeEvents`), minutes played and fatigue. No line-up -> none.
 */
export function activeRosterAt(
  roster: readonly PlayerProfile[],
  substitutions: readonly Substitution[],
  activeEvents: readonly MatchEvent[],
  currentMinute: number
): PlayerProfile[] {
  if (roster.length === 0) return [];
  const tNow = Math.max(0, currentMinute);
  const subIn = new Map<string, number>();
  const subOut = new Map<string, number>();
  const key = (team: string, name: string) => `${team}|${name.trim().toLowerCase()}`;
  const subs = substitutions.map((s, i) => ({ s, i })).sort((a, b) => a.s.minute - b.s.minute || a.i - b.i);
  for (const { s } of subs) {
    if (s.minute <= tNow + 1e-9) {
      if (s.player_out.trim()) subOut.set(key(s.team, s.player_out), s.minute);
      if (s.player_in.trim()) subIn.set(key(s.team, s.player_in), s.minute);
    }
  }
  const sentOff = new Set(
    activeEvents.filter((ev) => ev.type === "red_card" && ev.player.trim()).map((ev) => key(ev.team, ev.player))
  );

  return roster.map((pl) => {
    const k = key(pl.team, pl.name);
    let onPitch: boolean;
    let mins: number;
    if (pl.is_starter) {
      const out = subOut.get(k);
      if (out !== undefined) {
        onPitch = false;
        mins = Math.max(0, out);
      } else {
        onPitch = true;
        mins = tNow;
      }
    } else {
      const tIn = subIn.get(k);
      const out = subOut.get(k);
      if (tIn === undefined) {
        onPitch = false;
        mins = 0;
      } else if (out !== undefined && out >= tIn) {
        onPitch = false;
        mins = Math.max(0, out - tIn);
      } else {
        onPitch = true;
        mins = Math.max(0, tNow - tIn);
      }
    }
    if (sentOff.has(k)) onPitch = false;
    return {
      ...pl,
      is_on_pitch: onPitch,
      minutes_played: pyRound(mins, 1),
      fatigue_factor: onPitch ? fatigueFactor(mins) : 1,
    };
  });
}

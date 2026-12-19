import { describe, expect, it } from "vitest";
import { MatchSnapshot } from "@/lib/offline/match";
import { pyRound } from "@/lib/offline/pyformat";
import { DeviceAlerts, MAX_ALERTS } from "./alerts";
import { customMatch } from "./seeds";
import type { KeyValueStorage } from "./store";

function memory(): KeyValueStorage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}

const NOW = new Date("2026-12-19T10:00:00.000Z");

/** A match as the page shows it at `minute` (its full state and analytics), 1-0 up from 30'. */
function shown(minute: number) {
  const m = customMatch(
    { home_team: "Rivertown", away_team: "Hillford", initial_minute: 30, home_goals: 1, lambda_home_pre: 1.5, lambda_away_pre: 1.1 },
    "local-aaaaaaaaaaaa",
    NOW.toISOString()
  );
  const snap = new MatchSnapshot({ ...m.seed, summary: { ...m.seed.summary, current_minute: minute } });
  return { full: snap.fullState(), analytics: snap.analytics() };
}

describe("alert rules on this device", () => {
  it("fires a rule once its threshold is crossed, at that minute, and keeps it fired", () => {
    const storage = memory();
    const alerts = new DeviceAlerts(storage, () => NOW);
    const at30 = shown(30);
    const win = at30.full.current_query.probabilities.home_win;
    const rule = alerts.add({ match_id: "local-aaaaaaaaaaaa", metric: "home_win_prob", operator: "gt", threshold: 0.8, note: "  lock " });
    expect(rule).toMatchObject({ id: 1, triggered: false, note: "lock", created_at: NOW.toISOString() });
    const other = alerts.add({ match_id: "espn-1", metric: "draw_prob", operator: "lt", threshold: 0.5 });
    expect(other?.id).toBe(2);

    expect(win).toBeLessThan(0.8);
    const before = alerts.evaluate(at30.full, at30.analytics);
    expect(before).toHaveLength(1); // only this match's rules
    expect(before[0]).toMatchObject({ triggered: false, current_value: pyRound(win, 4) });

    const at85 = shown(85); // still 1-0, five minutes left
    expect(at85.full.current_query.probabilities.home_win).toBeGreaterThan(0.8);
    const fired = alerts.evaluate(at85.full, at85.analytics);
    expect(fired[0]).toMatchObject({ triggered: true, triggered_minute: 85 });
    // fired stays fired, at the minute it fired, across reloads
    const again = new DeviceAlerts(storage, () => NOW).evaluate(at30.full, at30.analytics);
    expect(again[0]).toMatchObject({ triggered: true, triggered_minute: 85 });
  });

  it("reads each metric from what the page shows", () => {
    const alerts = new DeviceAlerts(memory(), () => NOW);
    const { full, analytics } = shown(60);
    const id = "local-aaaaaaaaaaaa";
    const metrics = ["home_win_prob", "draw_prob", "away_win_prob", "goal_next_10m", "home_concede_10m", "away_concede_10m", "extra_time_prob"] as const;
    for (const metric of metrics) alerts.add({ match_id: id, metric, operator: "lt", threshold: 0.99 });
    const values = Object.fromEntries(alerts.evaluate(full, analytics).map((r) => [r.metric, r.current_value]));
    const p = full.current_query.probabilities;
    expect(values).toEqual({
      home_win_prob: pyRound(p.home_win, 4),
      draw_prob: pyRound(p.draw, 4),
      away_win_prob: pyRound(p.away_win, 4),
      goal_next_10m: pyRound(analytics.goal_threat.next_10m, 4),
      home_concede_10m: pyRound(analytics.goal_threat.home_concede_10m, 4),
      away_concede_10m: pyRound(analytics.goal_threat.away_concede_10m, 4),
      extra_time_prob: pyRound(analytics.knockout.extra_time_prob, 4),
    });
  });

  it("lists newest first, removes, refuses a threshold that can never fire, and keeps the newest " + MAX_ALERTS, () => {
    const alerts = new DeviceAlerts(memory(), () => NOW);
    expect(alerts.add({ match_id: "m", metric: "draw_prob", operator: "gt", threshold: 1 })).toBeNull();
    expect(alerts.add({ match_id: "m", metric: "draw_prob", operator: "gt", threshold: 0 })).toBeNull();
    for (let i = 0; i < MAX_ALERTS + 2; i++) alerts.add({ match_id: "m", metric: "draw_prob", operator: "gt", threshold: 0.5 });
    const listed = alerts.list("m");
    expect(listed).toHaveLength(MAX_ALERTS);
    expect(listed[0].id).toBe(MAX_ALERTS + 2);
    expect(alerts.remove(listed[0].id)).toBe(true);
    expect(alerts.remove(listed[0].id)).toBe(false);
    expect(alerts.list("other")).toEqual([]);
  });
});

// Alert rules are this device's own: kept here and checked against what the app shows for the match (the server's
// analytics for a server match, the device engine's for one played here), so one viewer's rules never fire for
// anyone else. The check mirrors the backend's former `evaluate_alerts`: a rule fires once, and stays fired.
import { pyRound } from "@/lib/offline/pyformat";
import type {
  AlertMetric,
  AlertRuleCreateRequest,
  AlertRuleResponse,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
} from "@/types/match";
import { browserStorage, type KeyValueStorage } from "./store";

const KEY = "liveprob.alerts.v1";
/** The most rules kept: past it, the oldest is dropped. */
export const MAX_ALERTS = 100;

type Rule = Omit<AlertRuleResponse, "current_value">;

function metricValue(metric: AlertMetric, full: MatchFullStateResponse, analytics: MatchAnalyticsResponse): number {
  const p = full.current_query.probabilities;
  const values: Record<AlertMetric, number> = {
    home_win_prob: p.home_win,
    draw_prob: p.draw,
    away_win_prob: p.away_win,
    goal_next_10m: analytics.goal_threat.next_10m,
    home_concede_10m: analytics.goal_threat.home_concede_10m,
    away_concede_10m: analytics.goal_threat.away_concede_10m,
    extra_time_prob: analytics.knockout.extra_time_prob,
  };
  return values[metric] ?? 0;
}

export class DeviceAlerts {
  constructor(
    private readonly storage: KeyValueStorage | null,
    private readonly now: () => Date = () => new Date()
  ) {}

  private read(): Rule[] {
    try {
      const raw: unknown = JSON.parse(this.storage?.getItem(KEY) ?? "[]");
      return Array.isArray(raw) ? raw.filter((r): r is Rule => typeof r?.id === "number" && typeof r?.match_id === "string") : [];
    } catch {
      return [];
    }
  }

  private write(rules: Rule[]): void {
    try {
      this.storage?.setItem(KEY, JSON.stringify(rules.slice(-MAX_ALERTS)));
    } catch {
      // storage full or unavailable: the rules last as long as the page
    }
  }

  /** A match's rules (every rule with no match id), newest first, as last checked. */
  list(matchId?: string): AlertRuleResponse[] {
    return this.read()
      .filter((r) => !matchId || r.match_id === matchId)
      .reverse()
      .map((r) => ({ ...r, current_value: null }));
  }

  /** null for a threshold that can never fire (a probability strictly inside (0, 1), as the server required) */
  add(req: AlertRuleCreateRequest): AlertRuleResponse | null {
    if (!(req.threshold > 0 && req.threshold < 1)) return null;
    const rules = this.read();
    const rule: Rule = {
      id: rules.reduce((m, r) => Math.max(m, r.id), 0) + 1,
      match_id: req.match_id,
      metric: req.metric,
      operator: req.operator,
      threshold: req.threshold,
      note: (req.note ?? "").trim().slice(0, 160),
      triggered: false,
      triggered_minute: null,
      created_at: this.now().toISOString(),
    };
    this.write([...rules, rule]);
    return { ...rule, current_value: null };
  }

  remove(id: number): boolean {
    const rules = this.read();
    const kept = rules.filter((r) => r.id !== id);
    if (kept.length === rules.length) return false;
    this.write(kept);
    return true;
  }

  /** Check the match's rules against what the app shows for it now: a rule whose threshold is crossed fires, at
   * the match's minute. Returns the match's rules, newest first, each with its metric's current value. */
  evaluate(full: MatchFullStateResponse, analytics: MatchAnalyticsResponse): AlertRuleResponse[] {
    const matchId = full.match.match_id;
    const rules = this.read();
    let fired = false;
    const out: AlertRuleResponse[] = [];
    for (const r of rules) {
      if (r.match_id !== matchId) continue;
      const value = pyRound(metricValue(r.metric, full, analytics), 4);
      const hit = r.operator === "lt" ? value <= r.threshold : value >= r.threshold;
      if (hit && !r.triggered) {
        r.triggered = true;
        r.triggered_minute = pyRound(full.match.current_minute, 1);
        fired = true;
      }
      out.push({ ...r, current_value: value });
    }
    if (fired) this.write(rules);
    return out.reverse();
  }
}

export const deviceAlerts = new DeviceAlerts(browserStorage());

import type {
  AlertRuleCreateRequest,
  AlertRuleResponse,
  ChainedScenarioStep,
  ChainedWhatIfResponse,
  CustomMatchCreateRequest,
  EventType,
  KnockoutConfig,
  Language,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchMarketsResponse,
  MatchSummary,
  OddsConvertResponse,
  PaperTradeCreateRequest,
  PaperTradeResponse,
  PortfolioSummaryResponse,
  TeamSide,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import {
  buildLocalAnalytics,
  buildLocalMarkets,
  createOfflineCustomMatch,
  createOfflineTradeFallback,
  getOfflineEmptyAlerts,
  getOfflineEmptyPortfolio,
  getOfflineMatchState,
  getOfflineMatchSummaries,
  localSolveOdds1X2,
  runOfflineChainedWhatIf,
  runOfflineWhatIf,
} from "@/lib/localEngineFallback";

const API_BASE = process.env.NEXT_PUBLIC_API_URL
  ? `${process.env.NEXT_PUBLIC_API_URL.replace(/\/$/, "")}/api/v1`
  : "/api/v1";

async function fetchJsonWithTimeout<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = 4000
): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      signal: ctrl.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchMatches(): Promise<MatchSummary[]> {
  try {
    return await fetchJsonWithTimeout<MatchSummary[]>(`${API_BASE}/matches`);
  } catch {
    return getOfflineMatchSummaries();
  }
}

export async function syncExternalMatches(): Promise<MatchSummary[]> {
  try {
    return await fetchJsonWithTimeout<MatchSummary[]>(`${API_BASE}/matches/sync-external`, {
      method: "POST",
    });
  } catch {
    return getOfflineMatchSummaries();
  }
}

export async function fetchMatchFullState(matchId: string): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/state`
    );
  } catch {
    return getOfflineMatchState(matchId);
  }
}

export async function fetchMatchMarkets(
  fullState: MatchFullStateResponse,
  kellyFraction = 0.25
): Promise<MatchMarketsResponse> {
  try {
    return await fetchJsonWithTimeout<MatchMarketsResponse>(
      `${API_BASE}/matches/${encodeURIComponent(fullState.match.match_id)}/markets?kelly_fraction=${kellyFraction}`
    );
  } catch {
    return buildLocalMarkets(fullState.match, fullState.current_query, kellyFraction);
  }
}

export async function fetchMatchAnalytics(
  fullState: MatchFullStateResponse
): Promise<MatchAnalyticsResponse> {
  try {
    return await fetchJsonWithTimeout<MatchAnalyticsResponse>(
      `${API_BASE}/matches/${encodeURIComponent(fullState.match.match_id)}/analytics`
    );
  } catch {
    return buildLocalAnalytics(fullState.match, fullState.markers);
  }
}

export async function postLiveTacticalStats(
  matchId: string,
  stats: LiveTacticalStats
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/stats`,
      {
        method: "POST",
        body: JSON.stringify(stats),
      }
    );
  } catch {
    return null;
  }
}

export async function postKnockoutConfig(
  matchId: string,
  config: KnockoutConfig
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/knockout`,
      {
        method: "POST",
        body: JSON.stringify(config),
      }
    );
  } catch {
    return null;
  }
}

export async function convertOdds1X2(
  oddsHome: number,
  oddsDraw: number,
  oddsAway: number
): Promise<OddsConvertResponse> {
  try {
    return await fetchJsonWithTimeout<OddsConvertResponse>(`${API_BASE}/odds/convert`, {
      method: "POST",
      body: JSON.stringify({
        odds_home: oddsHome,
        odds_draw: oddsDraw,
        odds_away: oddsAway,
      }),
    });
  } catch {
    return localSolveOdds1X2(oddsHome, oddsDraw, oddsAway);
  }
}

export async function createCustomMatch(
  payload: CustomMatchCreateRequest
): Promise<MatchFullStateResponse> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(`${API_BASE}/matches/custom`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  } catch {
    return createOfflineCustomMatch(payload);
  }
}

export async function postMatchControl(
  matchId: string,
  action: "play" | "pause" | "reset" | "seek" | "speed",
  opts?: { minute?: number; speed?: number }
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/control`,
      {
        method: "POST",
        body: JSON.stringify({
          action,
          minute: opts?.minute,
          speed: opts?.speed,
        }),
      }
    );
  } catch {
    return null;
  }
}

export async function postLiveMatchEvent(
  matchId: string,
  payload: { minute?: number; type: EventType; team: TeamSide; player?: string }
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/events`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  } catch {
    return null;
  }
}

export async function postWhatIfSimulation(
  match: MatchSummary,
  payload: WhatIfQueryRequest
): Promise<WhatIfSimulationResponse> {
  try {
    return await fetchJsonWithTimeout<WhatIfSimulationResponse>(
      `${API_BASE}/matches/${encodeURIComponent(match.match_id)}/what-if`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      5000
    );
  } catch {
    return runOfflineWhatIf(match, payload);
  }
}

export async function postChainedWhatIf(
  match: MatchSummary,
  steps: ChainedScenarioStep[],
  lang: Language
): Promise<ChainedWhatIfResponse> {
  try {
    return await fetchJsonWithTimeout<ChainedWhatIfResponse>(
      `${API_BASE}/matches/${encodeURIComponent(match.match_id)}/what-if/chain`,
      {
        method: "POST",
        body: JSON.stringify({
          steps,
          lang,
          added_time: match.added_time,
        }),
      },
      5000
    );
  } catch {
    return runOfflineChainedWhatIf(match, steps, lang);
  }
}

export async function fetchPortfolio(): Promise<PortfolioSummaryResponse> {
  try {
    return await fetchJsonWithTimeout<PortfolioSummaryResponse>(`${API_BASE}/portfolio`);
  } catch {
    return getOfflineEmptyPortfolio();
  }
}

export async function postPaperTrade(
  payload: PaperTradeCreateRequest
): Promise<PaperTradeResponse> {
  try {
    return await fetchJsonWithTimeout<PaperTradeResponse>(`${API_BASE}/portfolio/trades`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  } catch {
    return createOfflineTradeFallback(payload);
  }
}

export async function settlePaperTrade(
  tradeId: number,
  outcome: "won" | "lost" | "void"
): Promise<PaperTradeResponse | null> {
  try {
    return await fetchJsonWithTimeout<PaperTradeResponse>(
      `${API_BASE}/portfolio/trades/${tradeId}/settle`,
      {
        method: "POST",
        body: JSON.stringify({ outcome }),
      }
    );
  } catch {
    return null;
  }
}

export async function settleMatchPaperTrades(
  matchId: string
): Promise<PortfolioSummaryResponse | null> {
  try {
    return await fetchJsonWithTimeout<PortfolioSummaryResponse>(
      `${API_BASE}/portfolio/settle-match/${encodeURIComponent(matchId)}`,
      { method: "POST" }
    );
  } catch {
    return null;
  }
}

export async function deletePaperTrade(tradeId: number): Promise<boolean> {
  try {
    await fetchJsonWithTimeout<{ deleted: boolean }>(`${API_BASE}/portfolio/trades/${tradeId}`, {
      method: "DELETE",
    });
    return true;
  } catch {
    return false;
  }
}

export async function fetchAlerts(matchId?: string): Promise<AlertRuleResponse[]> {
  try {
    const qs = matchId ? `?match_id=${encodeURIComponent(matchId)}` : "";
    return await fetchJsonWithTimeout<AlertRuleResponse[]>(`${API_BASE}/alerts${qs}`);
  } catch {
    return getOfflineEmptyAlerts();
  }
}

export async function postAlertRule(
  payload: AlertRuleCreateRequest
): Promise<AlertRuleResponse | null> {
  try {
    return await fetchJsonWithTimeout<AlertRuleResponse>(`${API_BASE}/alerts`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  } catch {
    return null;
  }
}

export async function deleteAlertRule(alertId: number): Promise<boolean> {
  try {
    await fetchJsonWithTimeout<{ deleted: boolean }>(`${API_BASE}/alerts/${alertId}`, {
      method: "DELETE",
    });
    return true;
  } catch {
    return false;
  }
}

export function resolveWebSocketUrl(matchId: string): string | null {
  if (typeof window === "undefined") return null;
  if (process.env.NEXT_PUBLIC_WS_URL) {
    return `${process.env.NEXT_PUBLIC_WS_URL.replace(/\/$/, "")}/ws/matches/${encodeURIComponent(matchId)}`;
  }
  const host = window.location.hostname;
  if (host === "localhost" || host === "127.0.0.1") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${host}:8000/ws/matches/${encodeURIComponent(matchId)}`;
  }
  return null;
}

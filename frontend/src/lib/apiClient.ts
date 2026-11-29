import type {
  CustomMatchCreateRequest,
  EventType,
  MatchFullStateResponse,
  MatchSummary,
  OddsConvertResponse,
  TeamSide,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import {
  createOfflineCustomMatch,
  getOfflineMatchState,
  getOfflineMatchSummaries,
  localSolveOdds1X2,
  runOfflineWhatIf,
} from "@/lib/localEngineFallback";

const API_BASE = process.env.NEXT_PUBLIC_API_URL
  ? `${process.env.NEXT_PUBLIC_API_URL.replace(/\/$/, "")}/api/v1`
  : "/api/v1";

async function fetchJsonWithTimeout<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = 3500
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

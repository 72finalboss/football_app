import type {
  AlertRuleCreateRequest,
  AlertRuleResponse,
  BroadcastCasterDeskResponse,
  ChainedScenarioStep,
  ChainedWhatIfResponse,
  CoachDecisionLabResponse,
  CustomMatchCreateRequest,
  EventType,
  ExternalSyncRequest,
  KnockoutConfig,
  Language,
  LiveFeedStatus,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchSummary,
  ModelCalibrationReport,
  PlayerSwapRecommendation,
  RosterUpdateRequest,
  ShotLogCreateRequest,
  StatsBombCatalogEntry,
  StatsBombImportRequest,
  StatsBombSeasonEntry,
  SwapSimulateRequest,
  TeamPresetEntry,
  TeamSeasonStatsInput,
  TeamSide,
  TeamStrengthConvertResponse,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import {
  buildLocalAnalytics,
  buildLocalBroadcastDesk,
  buildLocalCoachLab,
  createOfflineCustomMatch,
  getOfflineCalibrationReport,
  getOfflineEmptyAlerts,
  getOfflineMatchState,
  getOfflineMatchSummaries,
  getOfflineStatsBombSeasons,
  getOfflineTeamPresets,
  localConvertSeasonStats,
  runOfflineChainedWhatIf,
  runOfflineWhatIf,
} from "@/lib/localEngineFallback";

const API_BASE = process.env.NEXT_PUBLIC_API_URL
  ? `${process.env.NEXT_PUBLIC_API_URL.replace(/\/$/, "")}/api/v1`
  : "/api/v1";

/** HTTP error from the backend (status > 0) or no answer at all (status 0: offline / timeout). */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function fetchJsonWithTimeout<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = 5000
): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      signal: ctrl.signal,
    });
  } catch (err) {
    const timedOut = err instanceof DOMException && err.name === "AbortError";
    throw new ApiError(
      0,
      timedOut
        ? `The backend did not answer within ${Math.round(timeoutMs / 1000)} s.`
        : "The backend is not reachable."
    );
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // non-JSON error body
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export interface MatchListResult {
  matches: MatchSummary[];
  /** true when the backend could not be reached and the bundled offline replays are shown instead */
  offline: boolean;
}

export async function fetchMatchList(): Promise<MatchListResult> {
  try {
    return { matches: await fetchJsonWithTimeout<MatchSummary[]>(`${API_BASE}/matches`), offline: false };
  } catch {
    return { matches: getOfflineMatchSummaries(), offline: true };
  }
}

export async function fetchMatches(): Promise<MatchSummary[]> {
  return (await fetchMatchList()).matches;
}

export async function fetchLiveFeedStatus(): Promise<LiveFeedStatus | null> {
  try {
    return await fetchJsonWithTimeout<LiveFeedStatus>(`${API_BASE}/live-feed/status`);
  } catch {
    return null;
  }
}

export interface ApiResult<T> {
  data: T | null;
  error?: string;
}

export async function syncExternalMatches(
  payload?: ExternalSyncRequest
): Promise<ApiResult<MatchSummary[]>> {
  try {
    const data = await fetchJsonWithTimeout<MatchSummary[]>(
      `${API_BASE}/matches/sync-external`,
      {
        method: "POST",
        body: payload ? JSON.stringify(payload) : undefined,
      },
      60000
    );
    return { data };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

export async function importEspnMatch(
  eventIdOrUrl: string
): Promise<ApiResult<MatchFullStateResponse>> {
  try {
    const data = await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/import-espn`,
      {
        method: "POST",
        body: JSON.stringify({ event_id_or_url: eventIdOrUrl }),
      },
      30000
    );
    return { data };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

export async function fetchStatsBombCompetitions(): Promise<StatsBombSeasonEntry[]> {
  try {
    return await fetchJsonWithTimeout<StatsBombSeasonEntry[]>(
      `${API_BASE}/statsbomb/competitions`,
      undefined,
      8000
    );
  } catch {
    return getOfflineStatsBombSeasons();
  }
}

export async function fetchStatsBombCatalog(
  competitionId = 55,
  seasonId = 282
): Promise<StatsBombCatalogEntry[]> {
  try {
    return await fetchJsonWithTimeout<StatsBombCatalogEntry[]>(
      `${API_BASE}/statsbomb/catalog?competition_id=${competitionId}&season_id=${seasonId}`,
      undefined,
      8000
    );
  } catch {
    return [];
  }
}

export async function fetchTeamPresets(
  season = "2026-27",
  league?: string
): Promise<TeamPresetEntry[]> {
  try {
    const qs = new URLSearchParams({ season });
    if (league) qs.set("league", league);
    return await fetchJsonWithTimeout<TeamPresetEntry[]>(
      `${API_BASE}/team-presets?${qs.toString()}`,
      undefined,
      8000
    );
  } catch {
    return getOfflineTeamPresets();
  }
}

export async function importStatsBombMatch(
  payload: StatsBombImportRequest
): Promise<ApiResult<MatchFullStateResponse>> {
  try {
    // An uncached match downloads its full event file from StatsBomb Open Data first
    const data = await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/statsbomb/import`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      90000
    );
    return { data };
  } catch (err) {
    // Offline: only the bundled replays exist locally — never substitute a different match
    const offline = err instanceof ApiError && err.status === 0;
    const local = offline ? getOfflineMatchState(`sb-${payload.statsbomb_match_id}`) : null;
    return local ? { data: local } : { data: null, error: errorText(err) };
  }
}

export async function fetchModelCalibration(): Promise<ModelCalibrationReport> {
  try {
    return await fetchJsonWithTimeout<ModelCalibrationReport>(`${API_BASE}/model/calibration`);
  } catch {
    return getOfflineCalibrationReport();
  }
}

export async function fetchMatchFullState(matchId: string): Promise<MatchFullStateResponse | null> {
  return (await fetchMatchFullStateResult(matchId)).data;
}

/** `notFound`: the backend answered and does not know this match (e.g. it restarted since the import). */
export async function fetchMatchFullStateResult(
  matchId: string
): Promise<ApiResult<MatchFullStateResponse> & { notFound?: boolean }> {
  try {
    const data = await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/state`
    );
    return { data };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return { data: null, error: err.message, notFound: true };
    }
    // Backend unreachable: bundled replays still work offline; any other match id has no local copy
    return { data: getOfflineMatchState(matchId), error: errorText(err) };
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
    return buildLocalAnalytics(fullState.match, fullState.markers, fullState.current_query);
  }
}

export async function fetchCoachDecisionLab(
  fullState: MatchFullStateResponse,
  side: TeamSide = "home"
): Promise<CoachDecisionLabResponse> {
  try {
    return await fetchJsonWithTimeout<CoachDecisionLabResponse>(
      `${API_BASE}/matches/${encodeURIComponent(fullState.match.match_id)}/coach-lab?side=${side}`
    );
  } catch {
    return buildLocalCoachLab(fullState.match, fullState.current_query, side);
  }
}

export async function fetchBroadcastCasterDesk(
  fullState: MatchFullStateResponse
): Promise<BroadcastCasterDeskResponse> {
  try {
    return await fetchJsonWithTimeout<BroadcastCasterDeskResponse>(
      `${API_BASE}/matches/${encodeURIComponent(fullState.match.match_id)}/broadcast-desk`
    );
  } catch {
    return buildLocalBroadcastDesk(fullState);
  }
}

export async function postPitchShot(
  matchId: string,
  payload: ShotLogCreateRequest
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/shots`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  } catch {
    return null;
  }
}

export async function postMatchRoster(
  matchId: string,
  payload: RosterUpdateRequest
): Promise<CoachDecisionLabResponse | null> {
  try {
    return await fetchJsonWithTimeout<CoachDecisionLabResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/roster`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  } catch {
    return null;
  }
}

export async function postSimulateSwap(
  matchId: string,
  payload: SwapSimulateRequest
): Promise<PlayerSwapRecommendation | null> {
  try {
    return await fetchJsonWithTimeout<PlayerSwapRecommendation>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/simulate-swap`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  } catch {
    return null;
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

export async function convertTeamSeasonStats(
  homeSeasonStats: TeamSeasonStatsInput,
  awaySeasonStats: TeamSeasonStatsInput
): Promise<TeamStrengthConvertResponse> {
  try {
    return await fetchJsonWithTimeout<TeamStrengthConvertResponse>(
      `${API_BASE}/strength/convert`,
      {
        method: "POST",
        body: JSON.stringify({
          home_season_stats: homeSeasonStats,
          away_season_stats: awaySeasonStats,
        }),
      }
    );
  } catch {
    return localConvertSeasonStats(homeSeasonStats, awaySeasonStats);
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

export async function postVarRollback(
  matchId: string,
  reason = "VAR Disallowed / Overturned"
): Promise<MatchFullStateResponse | null> {
  try {
    return await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/${encodeURIComponent(matchId)}/var-rollback`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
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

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
  SyncCompetition,
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchSummary,
  ModelCalibrationReport,
  PlayerSwapRecommendation,
  ProspectiveScorecardResponse,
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
  TrajectoryQueryResult,
  WhatIfQueryRequest,
  WhatIfSimulationResponse,
} from "@/types/match";
import { isOfflineMatchId, offlineAdapter } from "@/lib/offline/adapter";
import type { ShotFlags, ShotGeometry } from "@/lib/offline/engine";
import type { TrajectoryQueryParams } from "@/lib/offline/match";

export { isOfflineMatchId };
export type { ShotGeometry, TrajectoryQueryParams };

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
  const callerSignal = init?.signal;
  const forwardAbort = () => ctrl.abort();
  if (callerSignal?.aborted) ctrl.abort();
  callerSignal?.addEventListener("abort", forwardAbort);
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
    // cancelled by the caller (a newer request replaced it): not a connectivity problem
    if (callerSignal?.aborted) throw err;
    const timedOut = err instanceof DOMException && err.name === "AbortError";
    throw new ApiError(
      0,
      timedOut
        ? `The backend did not answer within ${Math.round(timeoutMs / 1000)} s.`
        : "The backend is not reachable."
    );
  } finally {
    clearTimeout(timer);
    callerSignal?.removeEventListener("abort", forwardAbort);
  }
  // The backend answers JSON only (errors too), so anything else came from something in front of it: the Next.js
  // proxy's bare HTTP 500 when nothing listens on the backend port, or the index.html a Capacitor app serves for
  // /api/v1 when it has no backend URL. Both mean no backend.
  if (!res.headers.get("content-type")?.includes("json")) {
    throw new ApiError(0, `No backend answered at ${API_BASE} (got HTTP ${res.status} without JSON).`);
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // malformed JSON error body
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function isUnreachable(err: unknown): boolean {
  return err instanceof ApiError && err.status === 0;
}

/**
 * The one backend / offline-engine seam: a match created offline never touches the network; otherwise the backend
 * answers, and the offline engine stands in only when the backend cannot be reached (status 0). HTTP errors
 * (4xx / 5xx) are rethrown: the backend answered and the offline engine must not paper over it.
 */
async function withOffline<T>(
  matchId: string | null,
  http: () => Promise<T>,
  offline: () => T | Promise<T>
): Promise<T> {
  if (matchId !== null && isOfflineMatchId(matchId)) return offline();
  try {
    return await http();
  } catch (err) {
    if (isUnreachable(err)) return offline();
    throw err;
  }
}

/** Writes with no offline equivalent: null when the match exists only offline or the request fails. */
async function writeOrNull<T>(matchId: string, http: () => Promise<T>): Promise<T | null> {
  if (isOfflineMatchId(matchId)) return null;
  try {
    return await http();
  } catch {
    return null;
  }
}

function matchUrl(matchId: string, path: string): string {
  return `${API_BASE}/matches/${encodeURIComponent(matchId)}/${path}`;
}

function postJson(body: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(body) };
}

export interface MatchListResult {
  matches: MatchSummary[];
  /** true when the backend could not be reached and only the matches created offline are shown */
  offline: boolean;
}

export async function fetchMatchList(): Promise<MatchListResult> {
  return withOffline<MatchListResult>(
    null,
    async () => ({ matches: await fetchJsonWithTimeout<MatchSummary[]>(`${API_BASE}/matches`), offline: false }),
    () => ({ matches: offlineAdapter.matchList(), offline: true })
  );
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

/** The competitions the ESPN sync can follow (the backend's competition table); null when the backend is unreachable. */
export async function fetchSyncCompetitions(): Promise<SyncCompetition[] | null> {
  try {
    return await fetchJsonWithTimeout<SyncCompetition[]>(`${API_BASE}/live-feed/competitions`);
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
      postJson({ event_id_or_url: eventIdOrUrl }),
      30000
    );
    return { data };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

/** The StatsBomb seasons known without asking the backend (shown until the full list arrives). */
export function bundledStatsBombSeasons(): StatsBombSeasonEntry[] {
  return offlineAdapter.statsBombSeasons();
}

export async function fetchStatsBombCompetitions(): Promise<StatsBombSeasonEntry[]> {
  return withOffline(
    null,
    () => fetchJsonWithTimeout<StatsBombSeasonEntry[]>(`${API_BASE}/statsbomb/competitions`, undefined, 8000),
    offlineAdapter.statsBombSeasons
  );
}

export async function fetchStatsBombCatalog(
  competitionId = 55,
  seasonId = 282
): Promise<StatsBombCatalogEntry[]> {
  return withOffline<StatsBombCatalogEntry[]>(
    null,
    () =>
      fetchJsonWithTimeout<StatsBombCatalogEntry[]>(
        `${API_BASE}/statsbomb/catalog?competition_id=${competitionId}&season_id=${seasonId}`,
        undefined,
        8000
      ),
    offlineAdapter.statsBombCatalog
  );
}

export async function fetchTeamPresets(
  season = "2026-27",
  league?: string
): Promise<TeamPresetEntry[]> {
  const qs = new URLSearchParams({ season });
  if (league) qs.set("league", league);
  return withOffline(
    null,
    () => fetchJsonWithTimeout<TeamPresetEntry[]>(`${API_BASE}/team-presets?${qs.toString()}`, undefined, 8000),
    offlineAdapter.teamPresets
  );
}

export async function importStatsBombMatch(
  payload: StatsBombImportRequest
): Promise<ApiResult<MatchFullStateResponse>> {
  try {
    // An uncached match downloads its full event file from StatsBomb Open Data first
    const data = await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/statsbomb/import`,
      postJson(payload),
      90000
    );
    return { data };
  } catch (err) {
    // Offline: only matches that exist offline can open — never substitute a different match
    const local = isUnreachable(err) ? offlineAdapter.matchState(`sb-${payload.statsbomb_match_id}`) : null;
    return local ? { data: local } : { data: null, error: errorText(err) };
  }
}

export async function fetchModelCalibration(): Promise<ModelCalibrationReport> {
  return withOffline(
    null,
    () => fetchJsonWithTimeout<ModelCalibrationReport>(`${API_BASE}/model/calibration`),
    offlineAdapter.calibrationReport
  );
}

/** The forward-in-time scorecard. It lives in the backend's database: the offline engine has no equivalent. */
export async function fetchProspectiveScorecard(): Promise<ApiResult<ProspectiveScorecardResponse>> {
  try {
    return { data: await fetchJsonWithTimeout<ProspectiveScorecardResponse>(`${API_BASE}/model/prospective-scorecard`) };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

export async function fetchMatchFullState(matchId: string): Promise<MatchFullStateResponse | null> {
  return (await fetchMatchFullStateResult(matchId)).data;
}

/** `notFound`: the match does not exist (the backend answered 404, or an offline match from an earlier session). */
export async function fetchMatchFullStateResult(
  matchId: string
): Promise<ApiResult<MatchFullStateResponse> & { notFound?: boolean }> {
  if (isOfflineMatchId(matchId)) {
    const data = offlineAdapter.matchState(matchId);
    return data ? { data } : { data: null, error: `Match '${matchId}' only existed offline`, notFound: true };
  }
  try {
    return { data: await fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "state")) };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return { data: null, error: err.message, notFound: true };
    }
    // Backend unreachable: matches that exist offline still open; any other match id has no local copy
    return { data: isUnreachable(err) ? offlineAdapter.matchState(matchId) : null, error: errorText(err) };
  }
}

export async function fetchMatchAnalytics(
  fullState: MatchFullStateResponse
): Promise<MatchAnalyticsResponse> {
  const id = fullState.match.match_id;
  return withOffline(
    id,
    () => fetchJsonWithTimeout<MatchAnalyticsResponse>(matchUrl(id, "analytics")),
    () => offlineAdapter.analytics(fullState)
  );
}

export async function fetchCoachDecisionLab(
  fullState: MatchFullStateResponse,
  side: TeamSide = "home"
): Promise<CoachDecisionLabResponse> {
  const id = fullState.match.match_id;
  return withOffline(
    id,
    () => fetchJsonWithTimeout<CoachDecisionLabResponse>(matchUrl(id, `coach-lab?side=${side}`)),
    () => offlineAdapter.coachLab(fullState, side)
  );
}

export async function fetchBroadcastCasterDesk(
  fullState: MatchFullStateResponse
): Promise<BroadcastCasterDeskResponse> {
  const id = fullState.match.match_id;
  return withOffline(
    id,
    () => fetchJsonWithTimeout<BroadcastCasterDeskResponse>(matchUrl(id, "broadcast-desk")),
    () => offlineAdapter.broadcastDesk(fullState)
  );
}

/**
 * tr.query at another minute of the match (ribbon scrubber, what-if previews): `GET /matches/{id}/query`. Unset
 * score / red-card fields are what the match had at that minute.
 */
export async function fetchTrajectoryQuery(
  fullState: MatchFullStateResponse,
  params: TrajectoryQueryParams,
  signal?: AbortSignal
): Promise<TrajectoryQueryResult> {
  const id = fullState.match.match_id;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null) qs.set(k, String(v));
  }
  return withOffline(
    id,
    () => fetchJsonWithTimeout<TrajectoryQueryResult>(matchUrl(id, `query?${qs.toString()}`), { signal }),
    () => offlineAdapter.trajectoryQuery(fullState, params)
  );
}

/** Instant on-device xG of a tapped shot (the same fitted model the backend logs the shot with). */
export function previewShotXg(x: number, y: number, team: TeamSide, flags: ShotFlags): ShotGeometry {
  return offlineAdapter.shotXgPreview(x, y, team, flags);
}

export async function postPitchShot(
  matchId: string,
  payload: ShotLogCreateRequest
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "shots"), postJson(payload))
  );
}

export async function postMatchRoster(
  matchId: string,
  payload: RosterUpdateRequest
): Promise<CoachDecisionLabResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<CoachDecisionLabResponse>(matchUrl(matchId, "roster"), postJson(payload))
  );
}

export async function postSimulateSwap(
  matchId: string,
  payload: SwapSimulateRequest
): Promise<PlayerSwapRecommendation | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<PlayerSwapRecommendation>(matchUrl(matchId, "simulate-swap"), postJson(payload))
  );
}

export async function postLiveTacticalStats(
  matchId: string,
  stats: LiveTacticalStats
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "stats"), postJson(stats))
  );
}

export async function postKnockoutConfig(
  matchId: string,
  config: KnockoutConfig
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "knockout"), postJson(config))
  );
}

export async function convertTeamSeasonStats(
  homeSeasonStats: TeamSeasonStatsInput,
  awaySeasonStats: TeamSeasonStatsInput
): Promise<TeamStrengthConvertResponse> {
  return withOffline(
    null,
    () =>
      fetchJsonWithTimeout<TeamStrengthConvertResponse>(
        `${API_BASE}/strength/convert`,
        postJson({ home_season_stats: homeSeasonStats, away_season_stats: awaySeasonStats })
      ),
    () => offlineAdapter.convertStrength(homeSeasonStats, awaySeasonStats)
  );
}

export async function createCustomMatch(
  payload: CustomMatchCreateRequest
): Promise<MatchFullStateResponse> {
  return withOffline(
    null,
    () => fetchJsonWithTimeout<MatchFullStateResponse>(`${API_BASE}/matches/custom`, postJson(payload)),
    () => offlineAdapter.createCustomMatch(payload)
  );
}

export async function postMatchControl(
  matchId: string,
  action: "play" | "pause" | "reset" | "seek" | "speed",
  opts?: { minute?: number; speed?: number }
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(
      matchUrl(matchId, "control"),
      postJson({ action, minute: opts?.minute, speed: opts?.speed })
    )
  );
}

export async function postLiveMatchEvent(
  matchId: string,
  payload: { minute?: number; type: EventType; team: TeamSide; player?: string }
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "events"), postJson(payload))
  );
}

export async function postVarRollback(
  matchId: string,
  reason = "VAR Disallowed / Overturned"
): Promise<MatchFullStateResponse | null> {
  return writeOrNull(matchId, () =>
    fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "var-rollback"), postJson({ reason }))
  );
}

export async function postWhatIfSimulation(
  match: MatchSummary,
  payload: WhatIfQueryRequest
): Promise<WhatIfSimulationResponse> {
  return withOffline(
    match.match_id,
    () => fetchJsonWithTimeout<WhatIfSimulationResponse>(matchUrl(match.match_id, "what-if"), postJson(payload)),
    () => offlineAdapter.whatIf(match, payload)
  );
}

export async function postChainedWhatIf(
  match: MatchSummary,
  steps: ChainedScenarioStep[],
  lang: Language
): Promise<ChainedWhatIfResponse> {
  return withOffline(
    match.match_id,
    () =>
      fetchJsonWithTimeout<ChainedWhatIfResponse>(
        matchUrl(match.match_id, "what-if/chain"),
        postJson({ steps, lang, added_time: match.added_time })
      ),
    () => offlineAdapter.chainedWhatIf(match, steps, lang)
  );
}

export async function fetchAlerts(matchId?: string): Promise<AlertRuleResponse[]> {
  const qs = matchId ? `?match_id=${encodeURIComponent(matchId)}` : "";
  return withOffline(
    matchId ?? null,
    () => fetchJsonWithTimeout<AlertRuleResponse[]>(`${API_BASE}/alerts${qs}`),
    offlineAdapter.alerts
  );
}

export async function postAlertRule(
  payload: AlertRuleCreateRequest
): Promise<AlertRuleResponse | null> {
  return writeOrNull(payload.match_id, () =>
    fetchJsonWithTimeout<AlertRuleResponse>(`${API_BASE}/alerts`, postJson(payload))
  );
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
  if (typeof window === "undefined" || isOfflineMatchId(matchId)) return null;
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

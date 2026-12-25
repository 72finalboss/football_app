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
  MatchSeed,
  MatchSummary,
  ModelCalibrationReport,
  PlayerSwapRecommendation,
  ProspectiveScorecardResponse,
  RosterUpdateRequest,
  ShotLogCreateRequest,
  StatsBombCatalogEntry,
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
import { deviceAlerts } from "@/lib/local/alerts";
import { localMatches, type PlaybackAction } from "@/lib/local/controller";
import { followList } from "@/lib/local/follows";
import { customMatch, newLocalId, replayOf, sandboxOf } from "@/lib/local/seeds";
import { REPLAY_ID_PREFIX, isLocalMatchId, type LocalMatch } from "@/lib/local/types";
import { offlineAdapter } from "@/lib/offline/adapter";
import type { ShotFlags, ShotGeometry } from "@/lib/offline/engine";
import type { TrajectoryQueryParams } from "@/lib/offline/match";

export { isLocalMatchId };
export type { LocalMatch, PlaybackAction, ShotGeometry, TrajectoryQueryParams };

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
 * The backend / offline-engine seam for what the server computes: the backend answers, and the offline engine stands
 * in only when the backend cannot be reached (status 0). HTTP errors (4xx / 5xx) are rethrown: the backend answered
 * and the offline engine must not paper over it.
 */
async function withOffline<T>(http: () => Promise<T>, offline: () => T | Promise<T>): Promise<T> {
  try {
    return await http();
  } catch (err) {
    if (isUnreachable(err)) return offline();
    throw err;
  }
}

/** What this device computes itself for a match it plays (`local`), or asks the server for (`server`). */
async function bySource<T>(matchId: string, local: () => T | null, server: () => Promise<T>): Promise<T> {
  if (!isLocalMatchId(matchId)) return server();
  const value = local();
  if (value === null) throw new ApiError(404, `Match '${matchId}' is not on this device`);
  return value;
}

function matchUrl(matchId: string, path: string): string {
  return `${API_BASE}/matches/${encodeURIComponent(matchId)}/${path}`;
}

function postJson(body: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(body) };
}

export interface MatchListResult {
  /** the server's matches (shared by every viewer, read-only): its shared list and the ones this device follows */
  matches: MatchSummary[];
  /** true when the backend could not be reached (only this device's own matches can be shown) */
  offline: boolean;
}

/** `since`: how far back the shared list goes (null: every match). This device's follows are always there. */
export async function fetchMatchList(since: Date | null = null): Promise<MatchListResult> {
  const follow = followList.ids();
  const params = new URLSearchParams();
  if (follow.length) params.set("follow", follow.join(","));
  if (since) params.set("since", since.toISOString());
  const query = params.toString(); // not `params.size`: iOS before 17 has none
  const qs = query ? `?${query}` : "";
  return withOffline<MatchListResult>(
    async () => ({ matches: await fetchJsonWithTimeout<MatchSummary[]>(`${API_BASE}/matches${qs}`), offline: false }),
    () => ({ matches: [], offline: true })
  );
}

/** A match kept on this device, with its summary now. */
export interface DeviceMatch {
  match: LocalMatch;
  summary: MatchSummary;
}

/** This device's own matches (custom matches, sandboxes, replays played here), changed most recently first. */
export function listDeviceMatches(): DeviceMatch[] {
  return localMatches
    .list()
    .map((match) => ({ match, summary: localMatches.summary(match.id) }))
    .filter((d): d is DeviceMatch => d.summary !== null);
}

export function deleteDeviceMatch(matchId: string): void {
  localMatches.remove(matchId);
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

/**
 * Sync fixtures. With competitions or a date this is the device's own sync: the matches it finds are followed by this
 * device (the server keeps the new ones off everyone else's list), and the answer is those matches. With no filter
 * it is the shared sync, answering the shared list.
 */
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
    if (payload?.leagues?.length || payload?.date) {
      followList.add(data.filter((m) => m.mode === "external").map((m) => m.match_id));
    }
    return { data };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

/** Follow an ESPN match by its event id or URL: the server polls it for the devices that follow it, and lists it
 * only for them (unless it is on the shared list anyway). */
export async function importEspnMatch(
  eventIdOrUrl: string
): Promise<ApiResult<MatchFullStateResponse>> {
  try {
    const data = await fetchJsonWithTimeout<MatchFullStateResponse>(
      `${API_BASE}/matches/import-espn`,
      postJson({ event_id_or_url: eventIdOrUrl }),
      30000
    );
    followList.add([data.match.match_id]);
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
    () => fetchJsonWithTimeout<StatsBombSeasonEntry[]>(`${API_BASE}/statsbomb/competitions`, undefined, 8000),
    offlineAdapter.statsBombSeasons
  );
}

export async function fetchStatsBombCatalog(
  competitionId = 55,
  seasonId = 282
): Promise<StatsBombCatalogEntry[]> {
  return withOffline<StatsBombCatalogEntry[]>(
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
    () => fetchJsonWithTimeout<TeamPresetEntry[]>(`${API_BASE}/team-presets?${qs.toString()}`, undefined, 8000),
    offlineAdapter.teamPresets
  );
}

export interface StatsBombMatchRef {
  statsbomb_match_id: number;
  competition_id: number;
  season_id: number;
}

/**
 * Import a StatsBomb Open Data match to play on this device: the server prepares its data once (an uncached match
 * downloads and parses its full event file first) and this device keeps it; nobody else sees it. A match already on
 * this device opens where it was left. Returns its id.
 */
export async function importStatsBombMatch(ref: StatsBombMatchRef): Promise<ApiResult<string>> {
  const id = `${REPLAY_ID_PREFIX}${ref.statsbomb_match_id}`;
  if (localMatches.get(id)) return { data: id };
  const qs = new URLSearchParams({
    statsbomb_match_id: String(ref.statsbomb_match_id),
    competition_id: String(ref.competition_id),
    season_id: String(ref.season_id),
  });
  try {
    const seed = await fetchJsonWithTimeout<MatchSeed>(`${API_BASE}/statsbomb/seed?${qs}`, undefined, 120000);
    localMatches.add(replayOf(seed, new Date().toISOString()));
    return { data: id };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

export async function fetchModelCalibration(): Promise<ModelCalibrationReport> {
  return withOffline(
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

/** `notFound`: the match does not exist (the backend answered 404, or a local match this device no longer has). */
export async function fetchMatchFullStateResult(
  matchId: string
): Promise<ApiResult<MatchFullStateResponse> & { notFound?: boolean }> {
  if (isLocalMatchId(matchId)) {
    const opened = await openDeviceMatch(matchId);
    return opened.data ? { data: localMatches.fullState(matchId) } : { ...opened, data: null };
  }
  try {
    return { data: await fetchJsonWithTimeout<MatchFullStateResponse>(matchUrl(matchId, "state")) };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      // an ESPN match this device follows that the server no longer keeps (it restarted, or nobody asked for a
      // while): follow it again
      if (matchId.startsWith(ESPN_ID_PREFIX) && followList.has(matchId)) {
        const again = await importEspnMatch(matchId.slice(ESPN_ID_PREFIX.length));
        if (again.data?.match.match_id === matchId) return { data: again.data };
      }
      return { data: null, error: err.message, notFound: true };
    }
    return { data: null, error: errorText(err) };
  }
}

const ESPN_ID_PREFIX = "espn-";

/** The data a match's copy on a device is made from (`GET /matches/{id}/seed`). */
async function fetchMatchSeed(matchId: string): Promise<MatchSeed> {
  return fetchJsonWithTimeout<MatchSeed>(matchUrl(matchId, "seed"), undefined, 30000);
}

/**
 * Make sure a match played on this device is here: a replay not played here before is fetched from the server once
 * (its data never changes); a custom match or sandbox exists only on the device that made it.
 */
export async function openDeviceMatch(matchId: string): Promise<ApiResult<LocalMatch> & { notFound?: boolean }> {
  const kept = localMatches.get(matchId);
  if (kept) return { data: kept };
  if (!matchId.startsWith(REPLAY_ID_PREFIX)) {
    return { data: null, error: `Match '${matchId}' is not on this device`, notFound: true };
  }
  try {
    const replay = replayOf(await fetchMatchSeed(matchId), new Date().toISOString());
    localMatches.add(replay);
    return { data: replay };
  } catch (err) {
    const notFound = err instanceof ApiError && err.status === 404;
    return { data: null, error: errorText(err), notFound };
  }
}

/**
 * "Open in Sandbox": copy a server match to this device, at the minute it is at now. Every control works on the copy,
 * and nobody else sees it. Returns the sandbox's id.
 */
export async function openSandbox(matchId: string): Promise<ApiResult<string>> {
  try {
    const sandbox = sandboxOf(await fetchMatchSeed(matchId), newLocalId(), new Date().toISOString());
    localMatches.add(sandbox);
    return { data: sandbox.id };
  } catch (err) {
    return { data: null, error: errorText(err) };
  }
}

export async function fetchMatchAnalytics(
  fullState: MatchFullStateResponse
): Promise<MatchAnalyticsResponse> {
  const id = fullState.match.match_id;
  return bySource(
    id,
    () => localMatches.analytics(id),
    () =>
      withOffline(
        () => fetchJsonWithTimeout<MatchAnalyticsResponse>(matchUrl(id, "analytics")),
        () => offlineAdapter.analytics(fullState)
      )
  );
}

export async function fetchCoachDecisionLab(
  fullState: MatchFullStateResponse,
  side: TeamSide = "home"
): Promise<CoachDecisionLabResponse> {
  const id = fullState.match.match_id;
  return bySource(
    id,
    () => localMatches.coachLab(id, side),
    () =>
      withOffline(
        () => fetchJsonWithTimeout<CoachDecisionLabResponse>(matchUrl(id, `coach-lab?side=${side}`)),
        () => offlineAdapter.coachLab(fullState, side)
      )
  );
}

export async function fetchBroadcastCasterDesk(
  fullState: MatchFullStateResponse
): Promise<BroadcastCasterDeskResponse> {
  const id = fullState.match.match_id;
  return bySource(
    id,
    () => localMatches.broadcastDesk(id),
    () =>
      withOffline(
        () => fetchJsonWithTimeout<BroadcastCasterDeskResponse>(matchUrl(id, "broadcast-desk")),
        () => offlineAdapter.broadcastDesk(fullState)
      )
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
  return bySource(
    id,
    () => localMatches.query(id, params),
    () =>
      withOffline(
        () => fetchJsonWithTimeout<TrajectoryQueryResult>(matchUrl(id, `query?${qs.toString()}`), { signal }),
        () => offlineAdapter.trajectoryQuery(fullState, params)
      )
  );
}

/** Instant on-device xG of a tapped shot (the same fitted model the backend logs the shot with). */
export function previewShotXg(x: number, y: number, team: TeamSide, flags: ShotFlags): ShotGeometry {
  return offlineAdapter.shotXgPreview(x, y, team, flags);
}

// ---- Changes: only a match played on this device can be changed (the server's matches are read-only). Each returns
// null for a server match, which the UI never offers to change.

export function logPitchShot(matchId: string, payload: ShotLogCreateRequest): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.addShot(matchId, payload) : null;
}

export function updateMatchRoster(matchId: string, payload: RosterUpdateRequest): CoachDecisionLabResponse | null {
  return isLocalMatchId(matchId) ? localMatches.updateRoster(matchId, payload) : null;
}

/** A substitution's effect; `apply_to_match` makes it, on a match played on this device only. */
export async function simulateSwap(
  matchId: string,
  payload: SwapSimulateRequest
): Promise<PlayerSwapRecommendation | null> {
  if (isLocalMatchId(matchId)) return localMatches.simulateSwap(matchId, payload);
  if (payload.apply_to_match) return null;
  try {
    return await fetchJsonWithTimeout<PlayerSwapRecommendation>(matchUrl(matchId, "simulate-swap"), postJson(payload));
  } catch {
    return null;
  }
}

export function updateLiveStats(matchId: string, stats: LiveTacticalStats): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.updateStats(matchId, stats) : null;
}

export function updateKnockoutConfig(matchId: string, config: KnockoutConfig): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.updateKnockout(matchId, config) : null;
}

export function controlMatch(
  matchId: string,
  action: PlaybackAction,
  opts?: { minute?: number; speed?: number }
): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.control(matchId, action, opts) : null;
}

export function addMatchEvent(
  matchId: string,
  payload: { minute?: number; type: EventType; team: TeamSide; player?: string }
): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.addEvent(matchId, payload) : null;
}

export function rollbackVar(matchId: string, reason = "VAR Disallowed / Overturned"): MatchFullStateResponse | null {
  return isLocalMatchId(matchId) ? localMatches.varRollback(matchId, reason) : null;
}

/** A custom match, made and kept on this device (nobody else sees it). */
export function createCustomMatch(payload: CustomMatchCreateRequest): MatchFullStateResponse {
  const match = customMatch(payload, newLocalId(), new Date().toISOString());
  localMatches.add(match);
  const fs = localMatches.fullState(match.id);
  if (!fs) throw new Error("The custom match could not be made");
  return fs;
}

export async function convertTeamSeasonStats(
  homeSeasonStats: TeamSeasonStatsInput,
  awaySeasonStats: TeamSeasonStatsInput
): Promise<TeamStrengthConvertResponse> {
  return withOffline(
    () =>
      fetchJsonWithTimeout<TeamStrengthConvertResponse>(
        `${API_BASE}/strength/convert`,
        postJson({ home_season_stats: homeSeasonStats, away_season_stats: awaySeasonStats })
      ),
    () => offlineAdapter.convertStrength(homeSeasonStats, awaySeasonStats)
  );
}

/** What-If runs on this device (the same engine the backend has): it costs the server nothing. */
export async function runWhatIf(match: MatchSummary, payload: WhatIfQueryRequest): Promise<WhatIfSimulationResponse> {
  return offlineAdapter.whatIf(match, payload);
}

export async function runChainedWhatIf(
  match: MatchSummary,
  steps: ChainedScenarioStep[],
  lang: Language
): Promise<ChainedWhatIfResponse> {
  return offlineAdapter.chainedWhatIf(match, steps, lang);
}

/** A match's alert rules, kept on this device, checked against what the app shows for it now (`analytics` null:
 * as last checked). */
export function matchAlerts(fullState: MatchFullStateResponse, analytics: MatchAnalyticsResponse | null): AlertRuleResponse[] {
  return analytics ? deviceAlerts.evaluate(fullState, analytics) : deviceAlerts.list(fullState.match.match_id);
}

/** Add an alert rule on this device (null for a threshold that can never fire). */
export function postAlertRule(payload: AlertRuleCreateRequest): AlertRuleResponse | null {
  return deviceAlerts.add(payload);
}

export function deleteAlertRule(alertId: number): boolean {
  return deviceAlerts.remove(alertId);
}

export function resolveWebSocketUrl(matchId: string): string | null {
  if (typeof window === "undefined" || isLocalMatchId(matchId)) return null;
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

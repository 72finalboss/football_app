import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CustomMatchCreateRequest, MatchFullStateResponse, MatchSeed } from "@/types/match";
import {
  ApiError,
  addMatchEvent,
  controlMatch,
  createCustomMatch,
  fetchMatchAnalytics,
  fetchMatchFullStateResult,
  fetchMatchList,
  fetchModelCalibration,
  fetchTrajectoryQuery,
  isLocalMatchId,
  runWhatIf,
  resolveWebSocketUrl,
  simulateSwap,
} from "@/lib/apiClient";

const fetchMock = vi.fn<typeof fetch>();

const CUSTOM_MATCH: CustomMatchCreateRequest = {
  home_team: "Rivertown",
  away_team: "Hillford",
  initial_minute: 30,
  home_goals: 1,
  away_goals: 0,
  home_reds: 0,
  away_reds: 0,
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Never answers; rejects like the browser when the request is aborted. */
function hangingFetch(_url: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  return new Promise((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
  });
}

function deviceMatch(): MatchFullStateResponse {
  return createCustomMatch(CUSTOM_MATCH);
}

/** A server match's state as the app last received it. */
function backendMatch(): MatchFullStateResponse {
  const local = deviceMatch();
  return { ...local, match: { ...local.match, match_id: "espn-1a2b3c4d", mode: "external" } };
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("backend / offline seam", () => {
  it("uses the offline engine when the backend is unreachable", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const list = await fetchMatchList();
    expect(list).toEqual({ matches: [], offline: true });
    const report = await fetchModelCalibration();
    expect(report.schema_version).toBeTruthy();
    const fs = backendMatch();
    const analytics = await fetchMatchAnalytics(fs);
    expect(analytics.match_id).toBe("espn-1a2b3c4d");
  });

  it("uses the offline engine when the backend times out", async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(hangingFetch);
    const pending = fetchModelCalibration();
    await vi.advanceTimersByTimeAsync(5000);
    await expect(pending).resolves.toMatchObject({ schema_version: expect.any(String) });
  });

  it("rejects backend HTTP errors instead of hiding them behind the offline engine", async () => {
    const fs = backendMatch();
    fetchMock.mockResolvedValueOnce(jsonResponse(404, { detail: "Match not found" }));
    await expect(fetchMatchAnalytics(fs)).rejects.toMatchObject({ status: 404, message: "Match not found" });
    fetchMock.mockResolvedValueOnce(jsonResponse(500, { detail: "boom" }));
    await expect(fetchModelCalibration()).rejects.toBeInstanceOf(ApiError);
    fetchMock.mockResolvedValueOnce(jsonResponse(500, { detail: "Internal Server Error" }));
    await expect(fetchMatchList()).rejects.toMatchObject({ status: 500 });
  });

  it("treats an answer without JSON as no backend", async () => {
    // the Next.js proxy when nothing listens on the backend port: a bare 500 with no content type
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 500 }));
    expect(await fetchMatchList()).toMatchObject({ offline: true });
    // a Capacitor app without a backend URL: its local server answers /api/v1/* with index.html
    fetchMock.mockResolvedValueOnce(
      new Response("<!DOCTYPE html><html></html>", { status: 200, headers: { "Content-Type": "text/html" } })
    );
    expect(await fetchMatchList()).toMatchObject({ offline: true });
  });

  it("does not fall back when the caller cancels the request", async () => {
    const fs = backendMatch();
    fetchMock.mockImplementation(hangingFetch);
    const ctrl = new AbortController();
    const pending = fetchTrajectoryQuery(fs, { minute: 40 }, ctrl.signal);
    ctrl.abort();
    await expect(pending).rejects.not.toBeInstanceOf(ApiError);
  });

  it("reports a 404 match state as not found", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(404, { detail: "Match 'x' not found" }));
    const res = await fetchMatchFullStateResult("espn-deadbeef");
    expect(res).toMatchObject({ data: null, notFound: true });
  });

  it("plays a custom match on this device without touching the network", async () => {
    const fs = deviceMatch();
    expect(isLocalMatchId(fs.match.match_id)).toBe(true);
    expect(fs.match.match_id).toMatch(/^local-[0-9a-f]{12}$/);
    expect(fs.match.state).toMatchObject({ home_goals: 1, away_goals: 0 });
    fetchMock.mockClear();

    const state = await fetchMatchFullStateResult(fs.match.match_id);
    expect(state.data?.match.match_id).toBe(fs.match.match_id);
    const q = await fetchTrajectoryQuery(fs, { minute: 10 });
    expect(q.state.home_goals).toBe(0);
    await fetchMatchAnalytics(fs);
    const whatIf = await runWhatIf(fs.match, { question: "What if Hillford score?", lang: "en" });
    expect(whatIf.scenario.target_team).toBe("away");
    expect(addMatchEvent(fs.match.match_id, { type: "goal", team: "away" })?.match.state.away_goals).toBe(1);
    expect(controlMatch(fs.match.match_id, "play")?.match.status).toBe("live");
    expect(resolveWebSocketUrl(fs.match.match_id)).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never asks the server to change a server match", async () => {
    const id = backendMatch().match.match_id;
    expect(isLocalMatchId(id)).toBe(false);
    expect(addMatchEvent(id, { type: "goal", team: "home" })).toBeNull();
    expect(controlMatch(id, "play")).toBeNull();
    const applied = await simulateSwap(id, { side: "home", player_out_id: "a", player_in_id: "b", apply_to_match: true });
    expect(applied).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reports a local match this device does not have as not found", async () => {
    const res = await fetchMatchFullStateResult("local-000000000000");
    expect(res).toMatchObject({ data: null, notFound: true });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("fetches a replay's data once, then plays it on this device", async () => {
    const fs = deviceMatch();
    const { readFileSync } = await import("node:fs");
    const { fileURLToPath } = await import("node:url");
    const replay = JSON.parse(
      readFileSync(fileURLToPath(new URL("./offline/__fixtures__/replay.json", import.meta.url)), "utf-8")
    ) as { seeds: MatchSeed[] };
    const seed = replay.seeds.find((s) => s.summary.match_id === "sb-3869685");
    expect(seed && fs).toBeTruthy();
    fetchMock.mockResolvedValueOnce(jsonResponse(200, seed));
    const first = await fetchMatchFullStateResult("sb-3869685");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/matches/sb-3869685/seed");
    expect(first.data?.match.state).toMatchObject({ home_goals: 2, away_goals: 0 });
    controlMatch("sb-3869685", "seek", { minute: 85 });
    const again = await fetchMatchFullStateResult("sb-3869685");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(again.data?.match.state).toMatchObject({ home_goals: 2, away_goals: 2 });
  });
});

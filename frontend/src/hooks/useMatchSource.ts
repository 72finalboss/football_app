"use client";

import { useCallback, useEffect, useState } from "react";
import {
  controlMatch,
  fetchMatchFullState,
  fetchMatchFullStateResult,
  isLocalMatchId,
  resolveWebSocketUrl,
  type LocalMatch,
  type PlaybackAction,
} from "@/lib/apiClient";
import { localMatches } from "@/lib/local/controller";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse } from "@/types/match";

/** How often a server match is fetched when no WebSocket reaches the backend. */
const POLL_MS = 1500;

export interface DeviceMatchInfo {
  kind: LocalMatch["kind"];
  origin: LocalMatch["origin"];
  /** its latest change could not be saved on the device (storage full): it is lost when the app closes */
  unsaved: boolean;
}

/**
 * A match's live state. A server match (a real ESPN fixture) is read-only: it is pushed over the WebSocket, or polled.
 * A match played on this device (a replay, a custom match, a sandbox) runs here: `control` plays, pauses, seeks and
 * resets it, for this viewer only.
 */
export function useMatchSource(matchId: string) {
  const setFullState = useMatchStore((s) => s.setFullState);
  const fullState = useMatchStore((s) => s.fullState);
  const [connected, setConnected] = useState(false);
  const [loadError, setLoadError] = useState<{ notFound: boolean; message: string } | null>(null);
  const [device, setDevice] = useState<DeviceMatchInfo | null>(null);
  const local = isLocalMatchId(matchId);

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | null = null;
    let pollInterval: ReturnType<typeof setInterval> | null = null;
    let ws: WebSocket | null = null;
    setLoadError(null);
    setDevice(null);

    const show = (fs: MatchFullStateResponse) => {
      if (!active) return;
      setFullState(fs);
      const m = localMatches.get(matchId);
      if (m) setDevice({ kind: m.kind, origin: m.origin, unsaved: localMatches.unsaved.has(matchId) });
    };

    const poll = () => {
      pollInterval ??= setInterval(async () => {
        const latest = await fetchMatchFullState(matchId);
        if (active && latest) setFullState(latest);
      }, POLL_MS);
    };

    void (async () => {
      const initial = await fetchMatchFullStateResult(matchId);
      if (!active) return;
      if (!initial.data) {
        setLoadError({ notFound: Boolean(initial.notFound), message: initial.error ?? "" });
        return;
      }
      show(initial.data);
      if (local) {
        unsubscribe = localMatches.subscribe(matchId, show);
        return;
      }
      // a server match: read-only updates pushed by the backend (the socket only listens), else polled
      const wsUrl = resolveWebSocketUrl(matchId);
      if (!wsUrl) {
        poll();
        return;
      }
      try {
        ws = new WebSocket(wsUrl);
        ws.onopen = () => active && setConnected(true);
        ws.onmessage = (ev) => {
          if (!active) return;
          try {
            const parsed = JSON.parse(ev.data) as MatchFullStateResponse & { type?: string };
            if (parsed.match && parsed.current_query) setFullState(parsed);
          } catch {
            // ignore a malformed message
          }
        };
        ws.onerror = () => active && setConnected(false);
        ws.onclose = () => {
          if (!active) return;
          setConnected(false);
          poll();
        };
      } catch {
        setConnected(false);
        poll();
      }
    })();

    return () => {
      active = false;
      unsubscribe?.();
      if (pollInterval) clearInterval(pollInterval);
      ws?.close();
      setConnected(false);
    };
  }, [matchId, local, setFullState]);

  /** Play, pause, seek, speed or reset a match played on this device (null for a server match: it is read-only). */
  const control = useCallback(
    async (action: PlaybackAction, opts?: { minute?: number; speed?: number }) => {
      controlMatch(matchId, action, opts);
    },
    [matchId]
  );

  // The store may still hold the previously opened match: never show it under this match's URL
  const current = fullState && fullState.match.match_id === matchId ? fullState : null;
  return {
    fullState: current,
    connected,
    device: local ? device : null,
    control: local ? control : null,
    loadError: current ? null : loadError,
  };
}

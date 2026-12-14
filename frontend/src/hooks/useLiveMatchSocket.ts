"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchMatchFullState,
  fetchMatchFullStateResult,
  isOfflineMatchId,
  postMatchControl,
  resolveWebSocketUrl,
} from "@/lib/apiClient";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse } from "@/types/match";

export function useLiveMatchSocket(matchId: string) {
  const setFullState = useMatchStore((s) => s.setFullState);
  const fullState = useMatchStore((s) => s.fullState);
  const [connected, setConnected] = useState(false);
  const [loadError, setLoadError] = useState<{ notFound: boolean; message: string } | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let active = true;
    let pollInterval: ReturnType<typeof setInterval> | null = null;
    setLoadError(null);

    const loadInitial = async () => {
      const initial = await fetchMatchFullStateResult(matchId);
      if (!active) return;
      if (initial.data) {
        setFullState(initial.data);
      } else {
        setLoadError({ notFound: Boolean(initial.notFound), message: initial.error ?? "" });
      }
    };
    void loadInitial();

    const wsUrl = resolveWebSocketUrl(matchId);
    if (wsUrl) {
      try {
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          if (active) setConnected(true);
        };
        ws.onmessage = (ev) => {
          if (!active) return;
          try {
            const parsed = JSON.parse(ev.data) as MatchFullStateResponse & { type?: string };
            if (parsed.type === "pong") return;
            if (parsed.match && parsed.current_query) {
              setFullState(parsed);
            }
          } catch {
            // ignore malformed message
          }
        };
        ws.onerror = () => {
          if (active) setConnected(false);
        };
        ws.onclose = () => {
          if (!active) return;
          setConnected(false);
          // Socket dropped: fall back to HTTP polling through the /api/v1 proxy
          if (!pollInterval) {
            pollInterval = setInterval(async () => {
              const latest = await fetchMatchFullState(matchId);
              if (active && latest) setFullState(latest);
            }, 1500);
          }
        };
      } catch {
        setConnected(false);
      }
    } else if (!isOfflineMatchId(matchId)) {
      // No socket URL (remote port-proxied web or Capacitor build): poll /api/v1; an offline match never changes
      pollInterval = setInterval(async () => {
        const latest = await fetchMatchFullState(matchId);
        if (active && latest) setFullState(latest);
      }, 1500);
    }

    return () => {
      active = false;
      if (pollInterval) clearInterval(pollInterval);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [matchId, setFullState]);

  const sendPlaybackCommand = useCallback(
    async (
      action: "play" | "pause" | "reset" | "seek" | "speed",
      opts?: { minute?: number; speed?: number }
    ) => {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            action,
            minute: opts?.minute,
            speed: opts?.speed,
          })
        );
        return;
      }
      const updated = await postMatchControl(matchId, action, opts);
      if (updated) {
        setFullState(updated);
      }
    },
    [matchId, setFullState]
  );

  // The store may still hold the previously opened match: never show it under this match's URL
  const current = fullState && fullState.match.match_id === matchId ? fullState : null;
  return { fullState: current, connected, sendPlaybackCommand, loadError: current ? null : loadError };
}

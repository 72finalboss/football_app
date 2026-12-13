"use client";

import { useCallback, useState } from "react";
import { postWhatIfSimulation } from "@/lib/apiClient";
import { useMatchStore } from "@/store/useMatchStore";
import type { WhatIfQueryRequest } from "@/types/match";

export function useWhatIfSimulator() {
  const fullState = useMatchStore((s) => s.fullState);
  const lang = useMatchStore((s) => s.lang);
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);
  const whatIfHistory = useMatchStore((s) => s.whatIfHistory);
  const pushWhatIfResult = useMatchStore((s) => s.pushWhatIfResult);
  const pinWhatIfToCharts = useMatchStore((s) => s.pinWhatIfToCharts);

  const [loading, setLoading] = useState(false);

  const simulateQuestion = useCallback(
    async (question: string) => {
      if (!fullState || !question.trim()) return null;
      setLoading(true);
      try {
        const res = await postWhatIfSimulation(fullState.match, {
          question: question.trim(),
          lang,
          added_time: fullState.match.added_time,
        });
        pushWhatIfResult(res);
        return res;
      } catch (err) {
        console.warn("What-If simulation failed.", err);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [fullState, lang, pushWhatIfResult]
  );

  const simulateSliders = useCallback(
    async (overrides: Omit<WhatIfQueryRequest, "lang">) => {
      if (!fullState) return null;
      setLoading(true);
      try {
        const res = await postWhatIfSimulation(fullState.match, {
          ...overrides,
          lang,
          added_time: fullState.match.added_time,
        });
        pushWhatIfResult(res);
        return res;
      } catch (err) {
        console.warn("What-If simulation failed.", err);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [fullState, lang, pushWhatIfResult]
  );

  return {
    loading,
    activeWhatIf,
    whatIfHistory,
    simulateQuestion,
    simulateSliders,
    pinWhatIfToCharts,
  };
}
